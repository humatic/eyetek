//! The installed Eyetek app's executable (Eyetek.exe, the .app's, the
//! AppImage's), in front of PyApp's, next to it as `eyetek-pyapp`.
//!
//! - Velopack runs it with its install, update and uninstall arguments, and
//!   kills it after 15 to 30 s: VelopackApp handles those and exits, before
//!   PyApp would start downloading Python and the packages.
//! - It starts PyApp's executable and waits for it, passing signals on,
//!   rather than replace itself with it: on macOS, the process that started
//!   the others is the one the camera and Accessibility permissions are
//!   asked for, and only this one has the .app's Info.plist.
//! - It sets EYETEK_LAUNCHER to its own path: what starting at login runs
//!   (see eyetek_app/autostart.py).
//! - Before the first run, and after an update, PyApp installs Python and
//!   the packages, which takes minutes: in a window that says how far
//!   along it is (setup.rs).
//! - On Windows it has no console window, nor does the app it starts.

#![cfg_attr(windows, windows_subsystem = "windows")]

mod setup;

use std::env;
use std::path::PathBuf;
use std::process::{exit, Command};

#[cfg(windows)]
const STUB: &str = "eyetek-pyapp.exe";
#[cfg(not(windows))]
const STUB: &str = "eyetek-pyapp";

fn main() {
    velopack::VelopackApp::build().run();

    let exe = env::current_exe().unwrap_or_else(|e| fail(&format!("own path: {e}")));
    let stub: PathBuf = exe.with_file_name(STUB);
    if env::args_os().nth(1).is_some_and(|a| a == setup::ARG) {
        setup::run(&stub);
    }
    if !setup::ready(&stub) {
        // Cancelled, or failed (its window said why): no app. Should the
        // setup's process not start, PyApp installs without a window.
        if Command::new(&exe)
            .arg(setup::ARG)
            .status()
            .is_ok_and(|s| !s.success())
        {
            exit(1);
        }
    }

    let mut command = Command::new(&stub);
    command
        .args(env::args_os().skip(1))
        .env("EYETEK_LAUNCHER", &exe);
    no_window(&mut command);
    let mut child = command
        .spawn()
        .unwrap_or_else(|e| fail(&format!("can't start {}: {e}", stub.display())));
    #[cfg(unix)]
    forward_signals(child.id());
    let status = child.wait().unwrap_or_else(|e| fail(&e.to_string()));
    exit(status.code().unwrap_or(1));
}

fn fail(message: &str) -> ! {
    eprintln!("Eyetek: {message}");
    exit(1)
}

/// PyApp's executable is a console one: on Windows, without the console
/// window it would open.
fn no_window(command: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(not(windows))]
    let _ = command;
}

/// Ctrl+C, a logout's SIGTERM, a closed terminal's SIGHUP: to the app too,
/// which quits as its Quit does.
#[cfg(unix)]
fn forward_signals(pid: u32) {
    use signal_hook::consts::{SIGHUP, SIGINT, SIGTERM};
    use signal_hook::iterator::Signals;
    let mut signals =
        Signals::new([SIGINT, SIGTERM, SIGHUP]).unwrap_or_else(|e| fail(&format!("signals: {e}")));
    std::thread::spawn(move || {
        for signal in signals.forever() {
            unsafe {
                libc::kill(pid as libc::pid_t, signal);
            }
        }
    });
}
