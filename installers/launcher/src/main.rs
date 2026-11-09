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
//! - On Windows it has no console window, nor does the app it starts,
//!   except on the first run after an install or update: PyApp then
//!   installs Python and the packages, which takes minutes, and its
//!   console shows how far along it is.

#![cfg_attr(windows, windows_subsystem = "windows")]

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
    #[cfg(windows)]
    setup_with_console(&stub);

    let mut command = Command::new(&stub);
    command.args(env::args_os().skip(1)).env("EYETEK_LAUNCHER", &exe);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }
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

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// After an install or an update (Velopack says which), PyApp installs
/// Python and the packages first: in a console window, which shows its
/// progress, before the app starts without one.
#[cfg(windows)]
fn setup_with_console(stub: &PathBuf) {
    use std::os::windows::process::CommandExt;
    const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;
    if env::var_os("VELOPACK_FIRSTRUN").is_none() && env::var_os("VELOPACK_RESTART").is_none() {
        return;
    }
    let _ = Command::new(stub)
        .args(["self", "restore"])
        .creation_flags(CREATE_NEW_CONSOLE)
        .status();
}

/// Ctrl+C, a logout's SIGTERM, a closed terminal's SIGHUP: to the app too,
/// which quits as its Quit does.
#[cfg(unix)]
fn forward_signals(pid: u32) {
    use signal_hook::consts::{SIGHUP, SIGINT, SIGTERM};
    use signal_hook::iterator::Signals;
    let mut signals = Signals::new([SIGINT, SIGTERM, SIGHUP])
        .unwrap_or_else(|e| fail(&format!("signals: {e}")));
    std::thread::spawn(move || {
        for signal in signals.forever() {
            unsafe {
                libc::kill(pid as libc::pid_t, signal);
            }
        }
    });
}
