//! Explorer's own folder dialog, for the project form on Windows.
use anyhow::Result;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

/// Asks for a folder, starting in `start`. `path` is null when the user cancels.
pub fn pick(start: Option<&Path>) -> Result<Value> {
    let path = show(start)?
        .map(|path| crate::library::readable_dir(&path))
        .transpose()?;
    Ok(json!({"path": path}))
}

#[cfg(not(windows))]
fn show(_start: Option<&Path>) -> Result<Option<PathBuf>> {
    anyhow::bail!("只有 Windows 能用资源管理器选择目录")
}

#[cfg(windows)]
fn show(start: Option<&Path>) -> Result<Option<PathBuf>> {
    use std::os::windows::ffi::OsStringExt;
    use windows::core::{w, HSTRING};
    use windows::Win32::Foundation::{ERROR_CANCELLED, RECT};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE,
    };
    use windows::Win32::UI::HiDpi::{
        SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
    };
    use windows::Win32::UI::Shell::{
        FileOpenDialog, IFileOpenDialog, IShellItem, SHCreateItemFromParsingName,
        FOS_FORCEFILESYSTEM, FOS_PICKFOLDERS, SIGDN_FILESYSPATH,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, GetForegroundWindow, GetWindowRect, SetForegroundWindow,
        WINDOW_EX_STYLE, WS_POPUP,
    };

    unsafe {
        let tern = GetForegroundWindow();
        // No foreground window: a session without a visible desktop, where the dialog would wait unseen.
        anyhow::ensure!(tern.0 != 0, "当前会话没有可用的桌面");
        // Without this the dialog is a blurry bitmap on a scaled display.
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)?;
        let dialog: IFileOpenDialog = CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)?;
        dialog.SetOptions(dialog.GetOptions()? | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM)?;
        dialog.SetTitle(w!("选择项目目录"))?;
        let folder = start.and_then(|path| {
            SHCreateItemFromParsingName::<_, _, IShellItem>(&HSTRING::from(path.as_os_str()), None).ok()
        });
        if let Some(folder) = &folder {
            dialog.SetFolder(folder)?;
        }
        // The dialog disables its owner until it closes, and a killed process never enables it
        // again. A hidden window owned by Tern takes that role: the dialog still stays above Tern.
        let mut area = RECT::default();
        let _ = GetWindowRect(tern, &mut area);
        let owner = CreateWindowExW(
            WINDOW_EX_STYLE(0),
            w!("STATIC"),
            None,
            WS_POPUP,
            area.left,
            area.top,
            area.right - area.left,
            area.bottom - area.top,
            tern,
            None,
            None,
            None,
        );
        let shown = dialog.Show(owner);
        let _ = SetForegroundWindow(tern);
        match shown {
            Err(error) if error.code() == ERROR_CANCELLED.to_hresult() => return Ok(None),
            shown => shown?,
        }
        let name = dialog.GetResult()?.GetDisplayName(SIGDN_FILESYSPATH)?;
        let path = PathBuf::from(std::ffi::OsString::from_wide(name.as_wide()));
        CoTaskMemFree(Some(name.0 as *const _));
        Ok(Some(path))
    }
}
