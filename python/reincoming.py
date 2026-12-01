import os
import sys


def replace_once(content: str, old: str, new: str, path: str, desc: str) -> str:
    count = content.count(old)
    if count != 1:
        raise RuntimeError(f"在 '{path}' 中修改 [{desc}] 失败：期望匹配 1 处，实际匹配 {count} 处")
    return content.replace(old, new, 1)


def write_utf8_lf(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def patch_hbb_config_rs(root: str) -> None:
    path = os.path.join(root, "libs", "hbb_common", "src", "config.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_fn = (
        "#[inline]\n"
        "pub fn is_incoming_only() -> bool {\n"
        "    HARD_SETTINGS\n"
        "        .read()\n"
        "        .unwrap()\n"
        '        .get("conn-type")\n'
        '        .map_or(false, |x| x == ("incoming"))\n'
        "}"
    )
    new_fn = (
        "#[inline]\n"
        "pub fn is_exe_name_incoming_only() -> bool {\n"
        '    let exe_path = std::env::var_os("RUSTDESK_APPNAME")\n'
        "        .filter(|s| !s.is_empty())\n"
        '        .or_else(|| std::env::var_os("APPIMAGE").filter(|s| !s.is_empty()))\n'
        "        .or_else(|| std::env::current_exe().ok().map(|p| p.into_os_string()))\n"
        "        .unwrap_or_default();\n"
        "    let file_stem = std::path::Path::new(&exe_path)\n"
        "        .file_stem()\n"
        "        .map(|s| s.to_string_lossy().to_lowercase())\n"
        "        .unwrap_or_default();\n"
        '    file_stem.contains("incoming") || file_stem.contains("被控")\n'
        "}\n\n"
        "#[inline]\n"
        "pub fn is_incoming_only() -> bool {\n"
        "    if HARD_SETTINGS\n"
        "        .read()\n"
        "        .unwrap()\n"
        '        .get("conn-type")\n'
        '        .map_or(false, |x| x == ("incoming"))\n'
        "    {\n"
        "        return true;\n"
        "    }\n"
        '    #[cfg(target_os = "linux")]\n'
        '    if std::env::var_os("APPIMAGE").is_some() && is_exe_name_incoming_only() {\n'
        "        return true;\n"
        "    }\n"
        "    false\n"
        "}"
    )
    content = replace_once(content, old_fn, new_fn, path, "添加文件名识别仅被控模式辅助函数")
    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：支持识别文件名中的 incoming / 被控 关键字。")


def patch_windows_rs(root: str) -> None:
    path = os.path.join(root, "src", "platform", "windows.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_install = (
        "    if let Some(lic) = get_license() {\n"
        '        Config::set_option("key".into(), lic.key);\n'
        '        Config::set_option("custom-rendezvous-server".into(), lic.host);\n'
        '        Config::set_option("api-server".into(), lic.api);\n'
        "    }"
    )
    new_install = (
        "    if let Some(lic) = get_license() {\n"
        '        Config::set_option("key".into(), lic.key);\n'
        '        Config::set_option("custom-rendezvous-server".into(), lic.host);\n'
        '        Config::set_option("api-server".into(), lic.api);\n'
        "    }\n"
        "    if config::is_exe_name_incoming_only() {\n"
        '        Config::set_option("conn-type".into(), "incoming".into());\n'
        '    } else if Config::get_option("conn-type") == "incoming" {\n'
        '        Config::set_option("conn-type".into(), "".into());\n'
        "    }"
    )
    content = replace_once(content, old_install, new_install, path, "Windows 安装时持久化或恢复 conn-type")

    old_uninstall = '    run_cmds(get_uninstall(kill_self, true)?, true, "uninstall")'
    new_uninstall = (
        '    if Config::get_option("conn-type") == "incoming" {\n'
        '        Config::set_option("conn-type".into(), "".into());\n'
        "    }\n"
        '    run_cmds(get_uninstall(kill_self, true)?, true, "uninstall")'
    )
    content = replace_once(content, old_uninstall, new_uninstall, path, "Windows 卸载时清理 conn-type 标记")

    old_bootstrap = (
        "    if let Ok(lic) = get_license_from_exe_name() {\n"
        "        *config::EXE_RENDEZVOUS_SERVER.write().unwrap() = lic.host.clone();\n"
        "    }"
    )
    new_bootstrap = (
        "    if let Ok(lic) = get_license_from_exe_name() {\n"
        "        *config::EXE_RENDEZVOUS_SERVER.write().unwrap() = lic.host.clone();\n"
        "    }\n"
        "    let is_incoming = if is_cur_exe_the_installed() {\n"
        '        if Config::get_option("conn-type") == "incoming" {\n'
        "            true\n"
        "        } else if std::env::args().len() <= 1 && is_self_service_running() {\n"
        "            crate::ipc::get_options()\n"
        '                .get("conn-type")\n'
        '                .map_or(false, |v| v == "incoming")\n'
        "        } else {\n"
        "            false\n"
        "        }\n"
        "    } else {\n"
        "        config::is_exe_name_incoming_only()\n"
        "    };\n"
        "    if is_incoming {\n"
        "        config::HARD_SETTINGS\n"
        "            .write()\n"
        "            .unwrap()\n"
        '            .insert("conn-type".to_owned(), "incoming".to_owned());\n'
        "    }"
    )
    content = replace_once(content, old_bootstrap, new_bootstrap, path, "Windows 启动时按文件名或安装状态启用仅被控模式")

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：Windows 便携运行与服务安装均已支持按文件名自动切换仅被控模式。")


def main() -> None:
    if len(sys.argv) < 2:
        print("❌ 用法: python3 reincoming.py <rustdesk_root_dir>")
        sys.exit(1)

    rustdesk_root = sys.argv[1]
    if not os.path.isdir(rustdesk_root):
        print(f"❌ 错误：找不到目录 '{rustdesk_root}'")
        sys.exit(1)

    try:
        patch_hbb_config_rs(rustdesk_root)
        patch_windows_rs(rustdesk_root)
    except Exception as err:
        print(f"❌ 错误：{err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
