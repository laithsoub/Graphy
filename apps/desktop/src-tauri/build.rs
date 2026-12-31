use std::process::Command;

fn main() {
    let sha = std::env::var("GITHUB_SHA")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .or_else(|| {
            Command::new("git")
                .args(["rev-parse", "HEAD"])
                .output()
                .ok()
                .filter(|o| o.status.success())
                .and_then(|o| String::from_utf8(o.stdout).ok())
                .map(|s| s.trim().to_owned())
        })
        .unwrap_or_else(|| "dev".to_owned());
    let short_sha: String = sha.chars().take(7).collect();
    println!("cargo:rustc-env=GRAPHY_BUILD_SHA={sha}");
    println!("cargo:rustc-env=GRAPHY_BUILD_SHORT_SHA={short_sha}");
    println!("cargo:rerun-if-env-changed=GITHUB_SHA");
    let run = std::env::var("GITHUB_RUN_NUMBER").unwrap_or_default();
    println!("cargo:rustc-env=GRAPHY_RUN_NUMBER={run}");
    println!("cargo:rerun-if-env-changed=GITHUB_RUN_NUMBER");
    tauri_build::build()
}
