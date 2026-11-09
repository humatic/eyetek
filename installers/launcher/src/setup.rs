//! The setup that comes before the app's first run, and after each update:
//! PyApp installs Python and the packages (minutes, and gigabytes with
//! CUDA), in a window that shows how far along it is.
//!
//! It runs in a process of its own (`eyetek --eyetek-setup`): the launcher,
//! which then waits on the app for hours, keeps no windowing toolkit (on
//! macOS, an app that stops answering its events blocks logging out).
//! Without a display (or OpenGL), it runs without the window: on Windows,
//! with a console instead.

use std::collections::VecDeque;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use eframe::egui;

pub const ARG: &str = "--eyetek-setup";
/// In PyApp's install folder once the setup has finished: PyApp itself
/// only looks for the folder, which an interrupted setup leaves behind
const MARKER: &str = ".eyetek-ready";
const TAIL: usize = 40; // lines of PyApp's output, for an error's details
const ICON: &[u8] = include_bytes!("../../../webui/public/icon-192.png");

/// Where PyApp installs (or has installed) Python and the packages: two
/// folders up from its Python.
fn install_dir(stub: &Path) -> Option<PathBuf> {
    let mut command = Command::new(stub);
    command
        .args(["self", "python-path"])
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    crate::no_window(&mut command);
    let out = command.output().ok().filter(|o| o.status.success())?;
    let python = PathBuf::from(String::from_utf8(out.stdout).ok()?.trim());
    Some(python.parent()?.parent()?.to_path_buf())
}

/// Whether PyApp's install is complete, so the app starts without a setup.
pub fn ready(stub: &Path) -> bool {
    install_dir(stub).is_some_and(|dir| dir.join(MARKER).is_file())
}

#[derive(Clone, PartialEq)]
enum Outcome {
    Running,
    Done,
    Failed,
    Cancelled,
}

struct State {
    outcome: Outcome,
    python: bool, // Python is there: the packages are what's left
    bytes: u64,   // in uv's cache since the start
    tail: VecDeque<String>,
    ctx: Option<egui::Context>,
}

type Shared = Arc<Mutex<State>>;

/// The setup, in its window if one can open. Exits 0 once it's done.
pub fn run(stub: &Path) -> ! {
    let Some(dir) = install_dir(stub) else {
        crate::fail(&format!("{} doesn't say where it installs", stub.display()))
    };
    // PyApp's folder for the app, whatever its version
    let app_dir = dir
        .parent()
        .and_then(Path::parent)
        .unwrap_or(&dir)
        .to_path_buf();
    let _ = fs::create_dir_all(&app_dir);
    // One setup at a time (`self restore` starts by deleting the install):
    // a second start leaves the first one's window be
    let lock = File::create(app_dir.join("setup.lock"))
        .unwrap_or_else(|e| crate::fail(&format!("setup lock: {e}")));
    if lock.try_lock().is_err() {
        std::process::exit(1);
    }

    // uv's downloads in a folder of the app's: what's measured, and kept
    // for the next version's setup
    let cache = app_dir.join("uv-cache");
    let log = app_dir.join("setup.log");
    let state: Shared = Arc::new(Mutex::new(State {
        outcome: Outcome::Running,
        python: false,
        bytes: 0,
        tail: VecDeque::new(),
        ctx: None,
    }));
    let pid = start(stub, &dir, &cache, &log, &state);

    let window = Window {
        state: state.clone(),
        pid,
        log: log.clone(),
        start: Instant::now(),
        grown: false,
    };
    if let Err(e) = window.show() {
        eprintln!("Eyetek: no setup window ({e}), setting up without one");
        without_window(&state);
    }
    let outcome = state.lock().unwrap().outcome.clone();
    if outcome == Outcome::Running {
        stop(pid); // the window closed: cancelled
    }
    std::process::exit(if outcome == Outcome::Done { 0 } else { 1 })
}

/// Starts PyApp's `self restore` (removes any install, then installs), and
/// the threads that follow it. Returns its process id.
fn start(stub: &Path, dir: &Path, cache: &Path, log: &Path, state: &Shared) -> u32 {
    let mut command = Command::new(stub);
    command
        .args(["self", "restore"])
        .env("UV_CACHE_DIR", cache)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    crate::no_window(&mut command);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0); // with uv, stopped as one
    }
    let mut child = command
        .spawn()
        .unwrap_or_else(|e| crate::fail(&format!("can't start {}: {e}", stub.display())));
    let pid = child.id();

    let log = Arc::new(Mutex::new(File::create(log).ok()));
    let readers = [
        reader(child.stdout.take().unwrap(), &log, state),
        reader(child.stderr.take().unwrap(), &log, state),
    ];

    let (marker, waiting) = (dir.join(MARKER), state.clone());
    thread::spawn(move || {
        let ok = child.wait().is_ok_and(|s| s.success());
        for reader in readers {
            let _ = reader.join(); // its output, all of it, before the end
        }
        let ok = ok && fs::write(marker, b"").is_ok();
        let mut state = waiting.lock().unwrap();
        if state.outcome == Outcome::Running {
            state.outcome = if ok { Outcome::Done } else { Outcome::Failed };
        }
        if let Some(ctx) = &state.ctx {
            ctx.request_repaint();
        }
    });

    let (dir, cache, measuring) = (dir.to_path_buf(), cache.to_path_buf(), state.clone());
    thread::spawn(move || {
        let before = size(&cache);
        loop {
            let (python, bytes) = (dir.is_dir(), size(&cache).saturating_sub(before));
            let mut state = measuring.lock().unwrap();
            if state.outcome != Outcome::Running {
                break;
            }
            (state.python, state.bytes) = (python, bytes);
            drop(state);
            thread::sleep(Duration::from_secs(2));
        }
    });
    pid
}

fn reader(
    pipe: impl Read + Send + 'static,
    log: &Arc<Mutex<Option<File>>>,
    state: &Shared,
) -> thread::JoinHandle<()> {
    let (log, state) = (log.clone(), state.clone());
    thread::spawn(move || {
        for line in BufReader::new(pipe).lines().map_while(Result::ok) {
            if let Some(file) = log.lock().unwrap().as_mut() {
                let _ = writeln!(file, "{line}");
            }
            let mut state = state.lock().unwrap();
            state.tail.push_back(line);
            if state.tail.len() > TAIL {
                state.tail.pop_front();
            }
        }
    })
}

/// The bytes in the files under `path`.
fn size(path: &Path) -> u64 {
    let Ok(entries) = fs::read_dir(path) else {
        return 0;
    };
    entries
        .flatten()
        .map(|entry| match entry.file_type() {
            Ok(t) if t.is_dir() => size(&entry.path()),
            Ok(t) if t.is_file() => entry.metadata().map_or(0, |m| m.len()),
            _ => 0, // links: what they point to is counted where it is
        })
        .sum()
}

/// Stops the setup, uv's processes with it. What it left, the next start's
/// setup removes; what uv downloaded, it reuses.
fn stop(pid: u32) {
    #[cfg(unix)]
    unsafe {
        libc::kill(-(pid as libc::pid_t), libc::SIGKILL);
    }
    #[cfg(windows)]
    {
        let mut command = Command::new("taskkill");
        command.args(["/F", "/T", "/PID", &pid.to_string()]);
        crate::no_window(&mut command);
        let _ = command.status();
    }
}

fn status_line(state: &State, elapsed: Duration) -> String {
    let what = if !state.python {
        "Getting Python".to_string()
    } else if state.bytes < 1_000_000 {
        "Getting PyTorch, MediaPipe and the rest".to_string()
    } else {
        format!(
            "Getting PyTorch, MediaPipe and the rest: {:.1} GB so far",
            state.bytes as f64 / 1e9
        )
    };
    let s = elapsed.as_secs();
    format!("{what}  ·  {}:{:02}", s / 60, s % 60)
}

/// Without a window: on Windows, a console says how far along it is.
fn without_window(state: &Shared) {
    #[cfg(windows)]
    unsafe {
        windows_sys::Win32::System::Console::AllocConsole();
    }
    println!("Setting up Eyetek: this happens once, and takes a few minutes.");
    let start = Instant::now();
    loop {
        let state = state.lock().unwrap();
        if state.outcome != Outcome::Running {
            println!();
            if state.outcome == Outcome::Failed {
                println!("Eyetek couldn't be set up:");
                for line in &state.tail {
                    println!("{line}");
                }
            }
            return;
        }
        print!("\r{}   ", status_line(&state, start.elapsed()));
        let _ = std::io::stdout().flush();
        drop(state);
        thread::sleep(Duration::from_secs(1));
    }
}

struct Window {
    state: Shared,
    pid: u32,
    log: PathBuf,
    start: Instant,
    grown: bool, // for the error's details
}

const WIDTH: f32 = 500.0;
const HEIGHT: f32 = 210.0;

impl Window {
    fn show(self) -> eframe::Result {
        let mut viewport = egui::ViewportBuilder::default()
            .with_title("Eyetek")
            .with_inner_size([WIDTH, HEIGHT])
            .with_resizable(false)
            .with_active(true);
        if let Ok(icon) = eframe::icon_data::from_png_bytes(ICON) {
            viewport = viewport.with_icon(icon);
        }
        let options = eframe::NativeOptions {
            viewport,
            centered: true,
            ..Default::default()
        };
        eframe::run_native(
            "Eyetek",
            options,
            Box::new(move |cc| {
                self.state.lock().unwrap().ctx = Some(cc.egui_ctx.clone());
                cc.egui_ctx.set_zoom_factor(1.2);
                Ok(Box::new(self))
            }),
        )
    }
}

impl eframe::App for Window {
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        let mut state = self.state.lock().unwrap();
        let closing = ctx.input(|i| i.viewport().close_requested());
        egui::CentralPanel::default().show(ui, |ui| {
            ui.add_space(8.0);
            match state.outcome {
                Outcome::Running | Outcome::Cancelled => {
                    ui.heading("Setting up Eyetek");
                    ui.add_space(6.0);
                    ui.label(
                        "Eyetek is downloading what it runs on. This happens \
                         once, and again after an update, and takes a few \
                         minutes: longer with an NVIDIA graphics card.",
                    );
                    ui.add_space(12.0);
                    ui.horizontal(|ui| {
                        ui.spinner();
                        ui.label(status_line(&state, self.start.elapsed()));
                    });
                    ui.add_space(12.0);
                    if ui.button("Cancel").clicked() || closing {
                        state.outcome = Outcome::Cancelled;
                        stop(self.pid);
                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                    }
                    ctx.request_repaint_after(Duration::from_millis(500));
                }
                Outcome::Done => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
                Outcome::Failed => {
                    ui.heading("Eyetek couldn't be set up");
                    ui.add_space(6.0);
                    ui.label(
                        "Check the internet connection, then start Eyetek \
                         again: it carries on where it stopped.",
                    );
                    ui.add_space(6.0);
                    let details = egui::CollapsingHeader::new("Details")
                        .default_open(false)
                        .show(ui, |ui| {
                            ui.label(format!("The setup's output is in {}", self.log.display()));
                            egui::ScrollArea::vertical()
                                .max_height(180.0)
                                .show(ui, |ui| {
                                    let tail = Vec::from(state.tail.clone()).join("\n");
                                    ui.monospace(tail);
                                });
                        });
                    let open = details.body_returned.is_some();
                    if open != self.grown {
                        // Room for them, and back
                        self.grown = open;
                        let height = if open { 400.0 } else { HEIGHT };
                        ctx.send_viewport_cmd(egui::ViewportCommand::InnerSize(
                            [WIDTH, height].into(),
                        ));
                    }
                    ui.add_space(12.0);
                    if ui.button("Quit").clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                    }
                }
            }
        });
    }
}
