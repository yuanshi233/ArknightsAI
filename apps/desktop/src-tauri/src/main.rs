#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::path::PathBuf;
use std::process::Command;
use std::sync::{Mutex, TryLockError};
use std::time::Duration;
use tauri::{path::BaseDirectory, Manager};

mod core_process;

const MAX_INPUT: usize = 256 * 1024;

fn core_command(app: &tauri::AppHandle) -> Result<Command, String> {
    let binary = app
        .path()
        .resolve("core/arknights-core.exe", BaseDirectory::Resource)
        .map_err(|_| "无法定位核心服务")?;
    if binary.is_file() {
        return Ok(Command::new(binary));
    }
    if cfg!(debug_assertions) {
        let python =
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../.venv/Scripts/python.exe");
        let mut command = Command::new(python);
        command.args(["-m", "arknights_ai.sidecar"]);
        return Ok(command);
    }
    Err("安装包缺少核心服务".into())
}

#[tauri::command]
async fn core_call(app: tauri::AppHandle, method: String, params: Value) -> Result<Value, String> {
    const METHODS: &[&str] = &[
        "status",
        "demo",
        "list_runs",
        "history",
        "import_state",
        "load_pack",
        "analyze",
        "record_choice",
        "record_outcome",
        "export",
        "inspect_image",
        "evaluate",
        "automation_status",
        "automation_focus",
        "automation_capture",
        "automation_click",
        "automation_observe",
        "automation_advance",
        "automation_maa_status",
        "automation_maa_start",
        "automation_maa_stop",
    ];
    if !METHODS.contains(&method.as_str()) || !params.is_object() {
        return Err("不支持的操作".into());
    }
    if serde_json::to_vec(&params)
        .map_err(|_| "请求格式无效")?
        .len()
        > MAX_INPUT
    {
        return Err("请求超过本地大小限制".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<Mutex<()>>();
        let _lock = state.try_lock().map_err(|error| match error {
            TryLockError::WouldBlock => "核心服务正在处理请求，请稍后重试",
            TryLockError::Poisoned(_) => "核心服务不可用",
        })?;
        let mut command = core_command(&app)?;
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let request = json!({"protocol_version": 1, "method": method, "params": params});
        let body = serde_json::to_vec(&request).map_err(|_| "请求格式无效")?;
        let output = core_process::exchange(command, body, Duration::from_secs(40))?;
        let envelope: Value =
            serde_json::from_slice(&output).map_err(|_| "核心服务返回了无效数据")?;
        if envelope.get("protocol_version") != Some(&json!(1)) {
            return Err("核心服务协议版本不匹配".into());
        }
        if let Some(error) = envelope.get("error").and_then(Value::as_str) {
            return Err(error.into());
        }
        envelope
            .get("result")
            .cloned()
            .ok_or("核心服务缺少结果".into())
    })
    .await
    .map_err(|_| "核心服务任务中断")?
}

fn main() {
    tauri::Builder::default()
        .manage(Mutex::new(()))
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![core_call])
        .run(tauri::generate_context!())
        .expect("failed to run Arknights AI desktop");
}
