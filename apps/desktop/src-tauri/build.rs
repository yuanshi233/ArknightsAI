fn main() {
    #[cfg(windows)]
    {
        let release = std::env::var("PROFILE").is_ok_and(|profile| profile == "release");
        if release && std::env::var_os("ARKNIGHTS_AI_NO_ADMIN_MANIFEST").is_none() {
            let windows = tauri_build::WindowsAttributes::new()
                .app_manifest(include_str!("windows-app-manifest.xml"));
            let attributes = tauri_build::Attributes::new().windows_attributes(windows);
            tauri_build::try_build(attributes).expect("failed to run Tauri build script");
            return;
        }
    }
    tauri_build::build()
}
