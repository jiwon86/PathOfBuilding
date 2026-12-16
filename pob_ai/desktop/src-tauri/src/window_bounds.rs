//! Physical window placement. The saved width and height are the client size;
//! the origin and the monitor's work area refer to the outer window.
use crate::settings::WindowBounds;
use crate::{diagnostics, hide_overlay, AppState, OVERLAY_LABEL, TREE_HUD_LABEL};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tauri::{Manager, PhysicalPosition, PhysicalSize, WebviewWindow, WindowEvent};

pub(super) const TREE_HUD_INITIAL_SIZE: (f64, f64) = (380., 540.);
pub(super) const TREE_HUD_MIN_SIZE: (f64, f64) = (280., 360.);

fn physical_size((width, height): (f64, f64), scale: f64) -> (u32, u32) {
    ((width * scale).round() as u32, (height * scale).round() as u32)
}

fn minimum_size(label: &str, scale: f64) -> (u32, u32) {
    let logical = match label {
        TREE_HUD_LABEL => TREE_HUD_MIN_SIZE,
        OVERLAY_LABEL => (680., 480.),
        _ => (640., 400.),
    };
    physical_size(logical, scale)
}

fn fit(
    saved: WindowBounds,
    area: WindowBounds,
    frame: (u32, u32),
    minimum: (u32, u32),
) -> WindowBounds {
    fn axis(pos: i32, size: u32, start: i32, span: u32, border: u32, min: u32) -> (i32, u32) {
        let available = span.saturating_sub(border).max(1);
        let size = size.max(min).min(available);
        let free = (available - size) as i64;
        let offset = pos as i64 - start as i64;
        let offset = if offset >= span as i64 || offset + (size + border) as i64 <= 0 {
            free / 2
        } else {
            offset.clamp(0, free)
        };
        (start.saturating_add_unsigned(offset as u32), size)
    }
    let (x, width) = axis(saved.x, saved.width, area.x, area.width, frame.0, minimum.0);
    let (y, height) = axis(saved.y, saved.height, area.y, area.height, frame.1, minimum.1);
    WindowBounds { x, y, width, height }
}

fn place(win: &WebviewWindow, state: &AppState, follow_cursor: bool) -> tauri::Result<()> {
    let saved = state.desktop().config.window_bounds.get(win.label()).copied();
    let inner = win.inner_size()?;
    let outer = win.outer_size()?;
    let pos = win.outer_position()?;
    let current = WindowBounds {
        x: pos.x,
        y: pos.y,
        width: inner.width,
        height: inner.height,
    };
    // A user may trigger a lookup before a drag has reached the save timer.
    let mut bounds = if follow_cursor {
        current
    } else {
        saved.unwrap_or(current)
    };
    let monitor = if follow_cursor {
        let cursor = win.cursor_position()?;
        win.monitor_from_point(cursor.x, cursor.y)?
    } else {
        win.monitor_from_point(
            bounds.x as f64 + bounds.width as f64 / 2.0,
            bounds.y as f64 + bounds.height as f64 / 2.0,
        )?
    };
    let monitor = match monitor {
        Some(monitor) => monitor,
        None => match win.primary_monitor()? {
            Some(primary) => primary,
            None => return Ok(()),
        },
    };
    let work = monitor.work_area();
    let area = WindowBounds {
        x: work.position.x,
        y: work.position.y,
        width: work.size.width,
        height: work.size.height,
    };
    let scale = monitor.scale_factor();
    let minimum = minimum_size(win.label(), scale);
    if follow_cursor && win.label() == TREE_HUD_LABEL {
        // Keep the HUD's logical size on a live monitor move. Saved bounds
        // already describe the destination monitor in physical pixels.
        (bounds.width, bounds.height) = physical_size(
            (inner.width as f64, inner.height as f64),
            scale / win.scale_factor()?,
        );
    }
    let frame = |outer: PhysicalSize<u32>, inner: PhysicalSize<u32>| {
        (outer.width.saturating_sub(inner.width), outer.height.saturating_sub(inner.height))
    };
    let mut target = fit(bounds, area, frame(outer, inner), minimum);
    let mut client_size = inner;
    if (pos.x, pos.y) != (target.x, target.y) {
        let changes_dpi = win.scale_factor()? != scale;
        win.set_position(PhysicalPosition::new(target.x, target.y))?;
        if changes_dpi {
            // Windows can change both the client area and the frame on WM_DPICHANGED.
            client_size = win.inner_size()?;
            target = fit(bounds, area, frame(win.outer_size()?, client_size), minimum);
            let moved = win.outer_position()?;
            if (moved.x, moved.y) != (target.x, target.y) {
                win.set_position(PhysicalPosition::new(target.x, target.y))?;
            }
        }
    }
    if (client_size.width, client_size.height) != (target.width, target.height) {
        win.set_size(PhysicalSize::new(target.width, target.height))?;
    }
    Ok(())
}

pub(super) fn restore(win: &WebviewWindow, state: &AppState, follow_cursor: bool) {
    if place(win, state, follow_cursor).is_err() {
        diagnostics::log("Could not restore window bounds");
    }
}

fn remember(win: &WebviewWindow, state: &AppState) {
    if win.is_minimized().unwrap_or(true) || win.is_maximized().unwrap_or(true) {
        return;
    }
    let (Ok(pos), Ok(size)) = (win.outer_position(), win.inner_size()) else { return };
    if size.width == 0 || size.height == 0 {
        return;
    }
    let bounds = WindowBounds {
        x: pos.x,
        y: pos.y,
        width: size.width,
        height: size.height,
    };
    let mut desktop = state.desktop();
    // An automatic move must not replace an unreadable settings file.
    if desktop.load_error.is_some() || desktop.config.window_bounds.get(win.label()) == Some(&bounds) {
        return;
    }
    let mut next = desktop.config.clone();
    next.window_bounds.insert(win.label().to_owned(), bounds);
    if state.settings_store.save(&next).is_ok() {
        desktop.config = next;
    } else {
        diagnostics::log("Could not persist window bounds");
    }
}

pub(super) fn watch(window: &WebviewWindow) {
    let app = window.app_handle().clone();
    let label = window.label().to_owned();
    let queued = Arc::new(AtomicBool::new(false));
    window.on_window_event(move |event| match event {
        WindowEvent::Moved(_) | WindowEvent::Resized(_) => {
            // Coalesce drag/resize events, with at most one timer per window.
            if queued.swap(true, Ordering::Relaxed) {
                return;
            }
            let queued = queued.clone();
            let app = app.clone();
            let label = label.clone();
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(Duration::from_millis(400)).await;
                queued.store(false, Ordering::Relaxed);
                if let Some(win) = app.get_webview_window(&label) {
                    remember(&win, &app.state::<Arc<AppState>>());
                }
            });
        }
        WindowEvent::CloseRequested { api, .. } => {
            if let Some(win) = app.get_webview_window(&label) {
                remember(&win, &app.state::<Arc<AppState>>());
                if label == OVERLAY_LABEL {
                    api.prevent_close();
                    let app = app.clone();
                    tauri::async_runtime::spawn(async move {
                        let state = app.state::<Arc<AppState>>();
                        if hide_overlay(&app, &win, &state).await.is_err() {
                            diagnostics::log("Could not hide overlay");
                        }
                    });
                }
            }
        }
        WindowEvent::Focused(false) if label == OVERLAY_LABEL => {
            let state = app.state::<Arc<AppState>>();
            if !state.settings_open.load(Ordering::SeqCst)
                && state.desktop().config.settings.hide_on_blur
            {
                if let Some(win) = app.get_webview_window(&label) {
                    let _ = win.hide();
                }
            }
        }
        _ => {}
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tree_hud_keeps_its_compact_size_and_scaled_minimum() {
        let area = WindowBounds {
            x: -1920,
            y: 0,
            width: 1920,
            height: 1040,
        };
        let (width, height) = physical_size(TREE_HUD_INITIAL_SIZE, 1.5);
        let saved = WindowBounds {
            x: -1800,
            y: 20,
            width,
            height,
        };
        let minimum = minimum_size(TREE_HUD_LABEL, 1.5);
        assert_eq!((width, height), (570, 810));
        assert_eq!(minimum, (420, 540));
        assert_eq!(fit(saved, area, (0, 0), minimum), saved);
        let small = WindowBounds {
            x: -150,
            y: 1000,
            width: 180,
            height: 200,
        };
        let fitted = fit(small, area, (0, 0), minimum);
        assert_eq!((fitted.width, fitted.height), minimum);
        assert_eq!((fitted.x, fitted.y), (-420, 500));
    }

    #[test]
    fn restores_on_negative_origin_and_respects_decorations_and_taskbar() {
        let area = WindowBounds { x: -1920, y: 0, width: 1920, height: 1040 };
        let saved = WindowBounds { x: -1200, y: 200, width: 1280, height: 1000 };
        let fitted = fit(saved, area, (16, 48), (640, 400));
        assert_eq!((fitted.x, fitted.y, fitted.height), (-1296, 0, 992));
        assert_eq!(fit(fitted, area, (16, 48), (640, 400)), fitted);
    }

    #[test]
    fn disconnected_or_smaller_monitor_cannot_strand_a_window() {
        let area = WindowBounds { x: 0, y: 40, width: 1600, height: 860 };
        let saved = WindowBounds { x: -1920, y: 120, width: 960, height: 680 };
        assert_eq!(fit(saved, area, (0, 0), (680, 480)).x, 320);
        let oversized = WindowBounds { x: i32::MAX, y: i32::MIN, width: u32::MAX, height: 0 };
        let fitted = fit(oversized, area, (0, 0), (680, 480));
        assert_eq!(fitted, WindowBounds { x: 0, y: 230, width: 1600, height: 480 });
    }
}
