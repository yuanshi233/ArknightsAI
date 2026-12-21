use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

const MAX_OUTPUT: usize = 16 * 1024 * 1024;

pub fn exchange(mut command: Command, body: Vec<u8>, timeout: Duration) -> Result<Vec<u8>, String> {
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "核心服务启动失败")?;
    let started = Instant::now();
    let mut input = child.stdin.take().expect("piped stdin");
    let output = child.stdout.take().expect("piped stdout");
    let (send, receive) = mpsc::channel();
    let writer = send.clone();
    thread::spawn(move || {
        let written = input.write_all(&body);
        drop(input);
        let _ = writer.send(written.map(|_| None).map_err(|_| "核心服务未接收请求"));
    });
    thread::spawn(move || {
        let mut bytes = Vec::new();
        let result = output
            .take((MAX_OUTPUT + 1) as u64)
            .read_to_end(&mut bytes)
            .map_err(|_| "读取核心服务失败")
            .and_then(|_| {
                if bytes.len() > MAX_OUTPUT {
                    Err("核心服务响应过大")
                } else {
                    Ok(Some(bytes))
                }
            });
        let _ = send.send(result);
    });

    let result = (|| {
        let mut output = Vec::new();
        for _ in 0..2 {
            let remaining = timeout.saturating_sub(started.elapsed());
            let received = receive
                .recv_timeout(remaining)
                .map_err(|error| match error {
                    mpsc::RecvTimeoutError::Timeout => "核心服务响应超时",
                    mpsc::RecvTimeoutError::Disconnected => "核心服务通信中断",
                })??;
            if let Some(bytes) = received {
                output = bytes;
            }
        }
        loop {
            if let Some(status) = child.try_wait().map_err(|_| "读取核心服务状态失败")? {
                return if status.success() {
                    Ok(output)
                } else {
                    Err("核心服务异常退出")
                };
            }
            let remaining = timeout.saturating_sub(started.elapsed());
            if remaining.is_zero() {
                return Err("核心服务响应超时");
            }
            thread::sleep(remaining.min(Duration::from_millis(10)));
        }
    })();
    if result.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    result.map_err(str::to_owned)
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;

    fn test_core(script: &str) -> Command {
        use std::os::windows::process::CommandExt;

        let mut command = Command::new("powershell.exe");
        command.creation_flags(0x08000000);
        command.args(["-NoProfile", "-NonInteractive", "-Command", script]);
        command
    }

    #[test]
    fn reads_reply_after_closing_request_pipe() {
        let command = test_core("[Console]::Write([Console]::In.ReadToEnd())");
        let result = exchange(command, b"payload".to_vec(), Duration::from_secs(10));
        assert_eq!(result.unwrap(), b"payload");
    }

    #[test]
    fn exits_on_timeout_even_if_request_pipe_is_full() {
        let command = test_core("Start-Sleep -Seconds 20");
        let started = Instant::now();
        let result = exchange(command, vec![b'x'; 256 * 1024], Duration::from_millis(250));
        assert_eq!(result.unwrap_err(), "核心服务响应超时");
        assert!(started.elapsed() < Duration::from_secs(5));

        let next = test_core("[Console]::Write([Console]::In.ReadToEnd())");
        assert_eq!(
            exchange(next, b"retry".to_vec(), Duration::from_secs(10)).unwrap(),
            b"retry"
        );
    }

    #[test]
    fn rejects_oversized_reply() {
        let command =
            test_core("[void][Console]::In.ReadToEnd(); [Console]::Write(('x' * 16777217))");
        let result = exchange(command, Vec::new(), Duration::from_secs(15));
        assert_eq!(result.unwrap_err(), "核心服务响应过大");
    }
}
