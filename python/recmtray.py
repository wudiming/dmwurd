import os
import re
import sys


def replace_once(content: str, old: str, new: str, path: str, desc: str) -> str:
    count = content.count(old)
    if count != 1:
        raise RuntimeError(f"在 '{path}' 中修改 [{desc}] 失败：期望匹配 1 处，实际匹配 {count} 处")
    return content.replace(old, new, 1)


def sub_once(content: str, pattern: str, repl: str, path: str, desc: str, flags: int = 0) -> str:
    new_content, count = re.subn(pattern, repl, content, count=0, flags=flags)
    if count != 1:
        raise RuntimeError(f"在 '{path}' 中正则修改 [{desc}] 失败：期望匹配 1 处，实际匹配 {count} 处")
    return new_content


def write_utf8_lf(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def patch_password_security_rs(root: str) -> None:
    path = os.path.join(root, "libs", "hbb_common", "src", "password_security.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content = sub_once(
        content,
        r'pub\s+fn\s+hide_cm\(\)\s*->\s*bool\s*\{\s*'
        r'approve_mode\(\)\s*==\s*ApproveMode::Password\s*'
        r'&&\s*verification_method\(\)\s*==\s*VerificationMethod::OnlyUsePermanentPassword\s*'
        r'&&\s*crate::config::option2bool\("allow-hide-cm",\s*&Config::get_option\("allow-hide-cm"\)\)\s*\}',
        (
            "pub fn hide_cm() -> bool {\n"
            "    approve_mode() != ApproveMode::Click\n"
            '        && crate::config::option2bool("allow-hide-cm", &Config::get_option("allow-hide-cm"))\n'
            "}"
        ),
        path,
        "解除 hide_cm 仅限固定密码的限制",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：解除隐藏 CM 窗口的固定密码限制。")


def patch_hbb_config_rs(root: str) -> None:
    path = os.path.join(root, "libs", "hbb_common", "src", "config.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content = replace_once(
        content,
        '        || option == "force-always-relay"\n    {\n        value == "Y"',
        '        || option == "force-always-relay"\n        || option == "hide-tray"\n    {\n        value == "Y"',
        path,
        "option2bool 支持 hide-tray 默认关闭",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：配置 hide-tray 默认值为关闭。")


def patch_ipc_rs(root: str) -> None:
    path = os.path.join(root, "src", "ipc.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content = sub_once(
        content,
        r'(\}\s*else\s+if\s+name\s*==\s*"hide_cm"\s*\{\s*)'
        r'value\s*=\s*if\s+crate::hbbs_http::sync::is_pro\(\)\s*\|\|\s*crate::common::is_custom_client\(\)\s*'
        r'\{\s*Some\(hbb_common::password_security::hide_cm\(\)\.to_string\(\)\)\s*\}\s*else\s*\{\s*None\s*\};',
        r"\1value = Some(hbb_common::password_security::hide_cm().to_string());",
        path,
        "移除 IPC 查询 hide_cm 时的 Pro/定制版限制",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：允许非 Pro 环境读取 hide_cm 状态。")


def patch_tray_rs(root: str) -> None:
    path = os.path.join(root, "src", "tray.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_start_tray = (
        "pub fn start_tray() {\n"
        '    if crate::ui_interface::get_builtin_option(keys::OPTION_HIDE_TRAY) == "Y" {'
    )
    new_start_tray = (
        "pub fn is_hide_tray() -> bool {\n"
        '    if crate::ui_interface::get_builtin_option(keys::OPTION_HIDE_TRAY) == "Y" {\n'
        "        return true;\n"
        "    }\n"
        '    #[cfg(target_os = "macos")]\n'
        "    {\n"
        '        hbb_common::config::Config::get_option(keys::OPTION_HIDE_TRAY) == "Y"\n'
        "    }\n"
        '    #[cfg(not(target_os = "macos"))]\n'
        "    {\n"
        "        crate::ipc::get_options()\n"
        "            .get(keys::OPTION_HIDE_TRAY)\n"
        '            .map(|v| v == "Y")\n'
        "            .unwrap_or(false)\n"
        "    }\n"
        "}\n\n"
        "pub fn start_tray() {\n"
        "    if is_hide_tray() {"
    )
    content = replace_once(content, old_start_tray, new_start_tray, path, "添加 is_hide_tray 并接入 start_tray")

    old_loop_head = (
        "    event_loop.run(move |event, _, control_flow| {\n"
        "        *control_flow = ControlFlow::WaitUntil(\n"
        "            std::time::Instant::now() + std::time::Duration::from_millis(100),\n"
        "        );"
    )
    new_loop_head = (
        "    let hide_tray_flag = Arc::new(std::sync::atomic::AtomicBool::new(is_hide_tray()));\n"
        '    #[cfg(target_os = "macos")]\n'
        "    let mut last_hide_tray = hide_tray_flag.load(std::sync::atomic::Ordering::Relaxed);\n"
        "    {\n"
        "        let hide_tray_flag = hide_tray_flag.clone();\n"
        "        std::thread::spawn(move || loop {\n"
        "            std::thread::sleep(std::time::Duration::from_secs(1));\n"
        "            hide_tray_flag.store(is_hide_tray(), std::sync::atomic::Ordering::Relaxed);\n"
        "        });\n"
        "    }\n"
        "    event_loop.run(move |event, _, control_flow| {\n"
        "        *control_flow = ControlFlow::WaitUntil(\n"
        "            std::time::Instant::now() + std::time::Duration::from_millis(100),\n"
        "        );\n"
        "        let cur_hide_tray = hide_tray_flag.load(std::sync::atomic::Ordering::Relaxed);\n"
        '        #[cfg(not(target_os = "macos"))]\n'
        "        if cur_hide_tray {\n"
        "            let _ = _tray_icon\n"
        "                .lock()\n"
        "                .unwrap()\n"
        "                .as_mut()\n"
        "                .map(|t| t.set_visible(false));\n"
        "            *_tray_icon.lock().unwrap() = None;\n"
        "            *control_flow = ControlFlow::Exit;\n"
        "            return;\n"
        "        }\n"
        '        #[cfg(target_os = "macos")]\n'
        "        if cur_hide_tray != last_hide_tray {\n"
        "            last_hide_tray = cur_hide_tray;\n"
        "            let _ = _tray_icon\n"
        "                .lock()\n"
        "                .unwrap()\n"
        "                .as_mut()\n"
        "                .map(|t| t.set_visible(!cur_hide_tray));\n"
        "        }"
    )
    content = replace_once(content, old_loop_head, new_loop_head, path, "添加托盘动态隐藏事件循环逻辑")

    content = replace_once(
        content,
        '            if crate::ui_interface::get_builtin_option(keys::OPTION_HIDE_TRAY) == "Y" {\n'
        "                return;\n"
        "            }",
        '            #[cfg(not(target_os = "macos"))]\n'
        "            if is_hide_tray() {\n"
        "                return;\n"
        "            }",
        path,
        "更新托盘初始化时的隐藏判断",
    )

    content = replace_once(
        content,
        "                Ok(tray) => _tray_icon = Arc::new(Mutex::new(Some(tray))),",
        "                Ok(tray) => {\n"
        '                    #[cfg(target_os = "macos")]\n'
        "                    if last_hide_tray {\n"
        "                        let _ = tray.set_visible(false);\n"
        "                    }\n"
        "                    _tray_icon = Arc::new(Mutex::new(Some(tray)));\n"
        "                }",
        path,
        "支持 macOS 托盘初始隐藏状态",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：支持通过设置项实时隐藏/恢复托盘图标。")


def patch_core_main_and_ui_interface(root: str) -> None:
    core_main_path = os.path.join(root, "src", "core_main.rs")
    with open(core_main_path, "r", encoding="utf-8") as f:
        core_content = f.read()

    core_content = replace_once(
        core_content,
        '        if should_check_start_tray && !crate::check_process("--tray", true) {',
        '        if should_check_start_tray && !crate::tray::is_hide_tray() && !crate::check_process("--tray", true) {',
        core_main_path,
        "启动主窗口时检查是否已开启隐藏托盘",
    )

    write_utf8_lf(core_main_path, core_content)
    print(f"✅ 已修改 '{core_main_path}'：隐藏托盘开启时不拉起 --tray 子进程。")

    ui_interface_path = os.path.join(root, "src", "ui_interface.rs")
    with open(ui_interface_path, "r", encoding="utf-8") as f:
        ui_content = f.read()

    ui_content = replace_once(
        ui_content,
        "        ipc::set_options(options.clone()).ok();\n    }",
        "        ipc::set_options(options.clone()).ok();\n"
        "        if key == keys::OPTION_HIDE_TRAY {\n"
        "            Config::set_option(key.clone(), value.clone());\n"
        '            #[cfg(any(target_os = "linux", target_os = "windows"))]\n'
        '            if value != "Y" {\n'
        '                #[cfg(target_os = "linux")]\n'
        '                let should_start_tray = crate::check_process("--server", false);\n'
        '                #[cfg(target_os = "windows")]\n'
        "                let should_start_tray = crate::platform::is_self_service_running()\n"
        "                    && crate::platform::is_cur_exe_the_installed();\n"
        '                if should_start_tray && !crate::check_process("--tray", true) {\n'
        '                    allow_err!(crate::run_me(vec!["--tray"]));\n'
        "                }\n"
        "            }\n"
        "        }\n"
        "    }",
        ui_interface_path,
        "取消隐藏托盘时立即重新拉起托盘进程",
    )

    write_utf8_lf(ui_interface_path, ui_content)
    print(f"✅ 已修改 '{ui_interface_path}'：取消勾选隐藏托盘后即时恢复托盘图标。")


def patch_flutter_main_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "main.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_cm_fn = (
        "void runConnectionManagerScreen() async {\n"
        "  await initEnv(kAppTypeConnectionManager);\n"
        "  _runApp(\n"
        "    '',\n"
        "    const DesktopServerPage(),\n"
        "    MyTheme.currentThemeMode(),\n"
        "  );\n"
        '  final hide = await bind.cmGetConfig(name: "hide_cm") == \'true\';\n'
        "  gFFI.serverModel.hideCm = hide;\n"
        "  if (hide) {\n"
        "    await hideCmWindow(isStartup: true);\n"
        "  } else {\n"
        "    await showCmWindow(isStartup: true);\n"
        "  }"
    )
    new_cm_fn = (
        "void runConnectionManagerScreen() async {\n"
        "  await initEnv(kAppTypeConnectionManager);\n"
        '  final hide = await bind.cmGetConfig(name: "hide_cm") == \'true\';\n'
        "  gFFI.serverModel.hideCm = hide;\n"
        "  _runApp(\n"
        "    '',\n"
        "    const DesktopServerPage(),\n"
        "    MyTheme.currentThemeMode(),\n"
        "  );\n"
        "  if (hide) {\n"
        "    await hideCmWindow(isStartup: true);\n"
        "  } else {\n"
        "    await showCmWindow(isStartup: true);\n"
        "  }"
    )
    content = replace_once(content, old_cm_fn, new_cm_fn, path, "先读取 hide_cm 再挂载 DesktopServerPage 消除竞态")

    old_show_hide = (
        "  } else if (_isCmReadyToShow) {\n"
        "    if (await windowManager.getOpacity() != 1) {\n"
        "      await windowManager.setOpacity(1);\n"
        "      await windowManager.focus();\n"
        "      await windowManager.minimize(); //needed\n"
        "      await windowManager.setSizeAlignment(\n"
        "          kConnectionManagerWindowSizeClosedChat, Alignment.topRight);\n"
        "      windowOnTop(null);\n"
        "    }\n"
        "  }\n"
        "}\n\n"
        "hideCmWindow({bool isStartup = false}) async {\n"
        "  if (isStartup) {\n"
        "    WindowOptions windowOptions = getHiddenTitleBarWindowOptions(\n"
        "        size: kConnectionManagerWindowSizeClosedChat);\n"
        "    windowManager.setOpacity(0);\n"
        "    await windowManager.waitUntilReadyToShow(windowOptions, null);\n"
        "    bind.mainHideDock();\n"
        "    await windowManager.minimize();\n"
        "    await windowManager.hide();\n"
        "    _isCmReadyToShow = true;\n"
        "  } else if (_isCmReadyToShow) {\n"
        "    if (await windowManager.getOpacity() != 0) {\n"
        "      await windowManager.setOpacity(0);\n"
        "      bind.mainHideDock();\n"
        "      await windowManager.minimize();\n"
        "      await windowManager.hide();\n"
        "    }\n"
        "  }\n"
        "}"
    )
    new_show_hide = (
        "  } else if (_isCmReadyToShow) {\n"
        "    if (await windowManager.getOpacity() != 1) {\n"
        "      await windowManager.setSkipTaskbar(false);\n"
        "      await windowManager.setOpacity(1);\n"
        "      await windowManager.focus();\n"
        "      await windowManager.minimize(); //needed\n"
        "      await windowManager.setSizeAlignment(\n"
        "          kConnectionManagerWindowSizeClosedChat, Alignment.topRight);\n"
        "      windowOnTop(null);\n"
        "    }\n"
        "  }\n"
        "}\n\n"
        "hideCmWindow({bool isStartup = false}) async {\n"
        "  if (isStartup) {\n"
        "    WindowOptions windowOptions = getHiddenTitleBarWindowOptions(\n"
        "        size: kConnectionManagerWindowSizeClosedChat, skipTaskbar: true);\n"
        "    await windowManager.setOpacity(0);\n"
        "    await windowManager.waitUntilReadyToShow(windowOptions, null);\n"
        "    await windowManager.setSkipTaskbar(true);\n"
        "    bind.mainHideDock();\n"
        "    await windowManager.hide();\n"
        "    _isCmReadyToShow = true;\n"
        "  } else if (_isCmReadyToShow) {\n"
        "    await windowManager.setOpacity(0);\n"
        "    await windowManager.setSkipTaskbar(true);\n"
        "    bind.mainHideDock();\n"
        "    await windowManager.hide();\n"
        "  }\n"
        "}"
    )
    content = replace_once(content, old_show_hide, new_show_hide, path, "隐藏 CM 窗口时启用 skipTaskbar 并移除多余 minimize")

    old_win_opts = (
        "WindowOptions getHiddenTitleBarWindowOptions(\n"
        "    {bool isMainWindow = false,\n"
        "    Size? size,\n"
        "    bool center = false,\n"
        "    bool? alwaysOnTop}) {\n"
        "  var defaultTitleBarStyle = TitleBarStyle.hidden;\n"
        "  // we do not hide titlebar on win7 because of the frame overflow.\n"
        "  if (kUseCompatibleUiMode) {\n"
        "    defaultTitleBarStyle = TitleBarStyle.normal;\n"
        "  }\n"
        "  return WindowOptions(\n"
        "    size: size,\n"
        "    center: center,\n"
        "    backgroundColor: (isMacOS && isMainWindow) ? null : Colors.transparent,\n"
        "    skipTaskbar: false,"
    )
    new_win_opts = (
        "WindowOptions getHiddenTitleBarWindowOptions(\n"
        "    {bool isMainWindow = false,\n"
        "    Size? size,\n"
        "    bool center = false,\n"
        "    bool? alwaysOnTop,\n"
        "    bool skipTaskbar = false}) {\n"
        "  var defaultTitleBarStyle = TitleBarStyle.hidden;\n"
        "  // we do not hide titlebar on win7 because of the frame overflow.\n"
        "  if (kUseCompatibleUiMode) {\n"
        "    defaultTitleBarStyle = TitleBarStyle.normal;\n"
        "  }\n"
        "  return WindowOptions(\n"
        "    size: size,\n"
        "    center: center,\n"
        "    backgroundColor: (isMacOS && isMainWindow) ? null : Colors.transparent,\n"
        "    skipTaskbar: skipTaskbar,"
    )
    content = replace_once(content, old_win_opts, new_win_opts, path, "getHiddenTitleBarWindowOptions 支持 skipTaskbar 参数")

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：彻底修复隐藏 CM 窗口偶发显示任务栏图标及预览的问题。")


def patch_flutter_common_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "common.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content = replace_once(
        content,
        "  if (id == null) {\n    // main window\n    if (stateGlobal.isMinimized) {",
        "  if (id == null) {\n"
        "    // main window\n"
        "    if (desktopType == DesktopType.cm && gFFI.serverModel.hideCm) {\n"
        "      return;\n"
        "    }\n"
        "    if (stateGlobal.isMinimized) {",
        path,
        "禁止隐藏状态下的 CM 窗口被 windowOnTop 重新拉起",
    )

    content = replace_once(
        content,
        '      option == kOptionForceAlwaysRelay) {\n    res = value == "Y";',
        '      option == kOptionForceAlwaysRelay ||\n      option == \'hide-tray\') {\n    res = value == "Y";',
        path,
        "Flutter option2bool 支持 hide-tray",
    )
    content = replace_once(
        content,
        "      option == kOptionForceAlwaysRelay) {\n    res = b ? 'Y' : defaultOptionNo;",
        "      option == kOptionForceAlwaysRelay ||\n      option == 'hide-tray') {\n    res = b ? 'Y' : defaultOptionNo;",
        path,
        "Flutter bool2option 支持 hide-tray",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：拦截隐藏 CM 时的 windowOnTop 并同步 hide-tray 转换。")


def patch_server_and_chat_models(root: str) -> None:
    server_model_path = os.path.join(root, "flutter", "lib", "models", "server_model.dart")
    with open(server_model_path, "r", encoding="utf-8") as f:
        content = f.read()

    content = sub_once(
        content,
        r'/\*\s*//\s*initi(?:t)?al _hideCm at startup.*?\*/',
        (
            "if (desktopType == DesktopType.cm) {\n"
            "      hideCm = true;\n"
            "    } else {\n"
            "      final initApproveMode = bind.mainGetOptionSync(key: kOptionApproveMode);\n"
            "      hideCm = initApproveMode != 'click' &&\n"
            "          option2bool(\n"
            "              'allow-hide-cm', bind.mainGetOptionSync(key: 'allow-hide-cm'));\n"
            "    }"
        ),
        server_model_path,
        "启用 ServerModel 初始化读取 hideCm（CM 进程初始默认隐藏防闪烁）",
        flags=re.DOTALL,
    )

    content = sub_once(
        content,
        r'/\*\s*var hideCm = option2bool\(.*?\*/',
        (
            "final newHideCm = desktopType == DesktopType.cm\n"
            "        ? (await bind.cmGetConfig(name: 'hide_cm') == 'true')\n"
            "        : (approveMode != 'click' &&\n"
            "            option2bool(\n"
            "                'allow-hide-cm', await bind.mainGetOption(key: 'allow-hide-cm')));"
        ),
        server_model_path,
        "启用 updatePasswordModel 计算 newHideCm",
        flags=re.DOTALL,
    )

    content = sub_once(
        content,
        r'/\*\s*if \(_hideCm != hideCm\) \{.*?\*/',
        (
            "if (hideCm != newHideCm) {\n"
            "      hideCm = newHideCm;\n"
            "      if (desktopType == DesktopType.cm) {\n"
            "        if (hideCm) {\n"
            "          await hideCmWindow();\n"
            "        } else {\n"
            "          await showCmWindow();\n"
            "        }\n"
            "      }\n"
            "      update = true;\n"
            "    }"
        ),
        server_model_path,
        "启用 updatePasswordModel 同步 hideCm 状态",
        flags=re.DOTALL,
    )

    write_utf8_lf(server_model_path, content)
    print(f"✅ 已修改 '{server_model_path}'：恢复并放宽 hideCm 状态同步逻辑。")

    chat_model_path = os.path.join(root, "flutter", "lib", "models", "chat_model.dart")
    with open(chat_model_path, "r", encoding="utf-8") as f:
        chat_content = f.read()

    chat_content = replace_once(
        chat_content,
        "    if (desktopType == DesktopType.cm) {\n      await showCmWindow();\n    }",
        "    if (desktopType == DesktopType.cm && !session.serverModel.hideCm) {\n      await showCmWindow();\n    }",
        chat_model_path,
        "隐藏 CM 窗口时收到聊天不自动弹窗",
    )

    write_utf8_lf(chat_model_path, chat_content)
    print(f"✅ 已修改 '{chat_model_path}'：隐藏 CM 窗口时保持静默不弹窗。")


def patch_desktop_setting_page_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "desktop", "pages", "desktop_setting_page.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    content = replace_once(
        content,
        "            // if (usePassword)\n"
        "            //   hide_cm(!locked).marginOnly(left: _kContentHSubMargin - 6),\n"
        "            if (usePassword) radios[2],",
        "            if (usePassword) radios[2],\n"
        "            if (usePassword)\n"
        "              hide_cm(!locked).marginOnly(left: _kContentHMargin - 6),",
        path,
        "开启设置页中的隐藏连接管理窗口复选框",
    )

    content = replace_once(
        content,
        "          final enableHideCm = model.approveMode == 'password' &&\n"
        "              model.verificationMethod == kUsePermanentPassword;\n"
        "          onHideCmChanged(bool? b) {\n"
        "            if (b != null) {\n"
        "              bind.mainSetOption(\n"
        "                  key: 'allow-hide-cm', value: bool2option('allow-hide-cm', b));\n"
        "            }\n"
        "          }",
        "          final enableHideCm = model.approveMode != 'click';\n"
        "          onHideCmChanged(bool? b) async {\n"
        "            if (b != null) {\n"
        "              await bind.mainSetOption(\n"
        "                  key: 'allow-hide-cm', value: bool2option('allow-hide-cm', b));\n"
        "              await model.updatePasswordModel();\n"
        "            }\n"
        "          }",
        path,
        "允许临时密码与混合密码模式下勾选隐藏连接管理窗口",
    )

    content = replace_once(
        content,
        "      _OptionCheckBox(context, 'keep-awake-during-incoming-sessions-label',\n"
        "          kOptionKeepAwakeDuringIncomingSessions,\n"
        "          reverse: false, enabled: enabled),",
        "      _OptionCheckBox(context, 'keep-awake-during-incoming-sessions-label',\n"
        "          kOptionKeepAwakeDuringIncomingSessions,\n"
        "          reverse: false, enabled: enabled),\n"
        "      if (!isWeb)\n"
        "        _OptionCheckBox(context, 'Hide tray icon', 'hide-tray',\n"
        "            reverse: false, enabled: enabled),",
        path,
        "在安全设置中添加隐藏托盘图标复选框",
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：已在【设置 -> 安全】中开启隐藏 CM 窗口与隐藏托盘图标开关。")


def patch_lang_files(root: str) -> None:
    cn_path = os.path.join(root, "src", "lang", "cn.rs")
    with open(cn_path, "r", encoding="utf-8") as f:
        cn = f.read()
    cn = replace_once(
        cn,
        '        ("Hide connection management window", "隐藏连接管理窗口"),\n'
        '        ("hide_cm_tip", "在只允许密码连接并且只用固定密码的情况下才允许隐藏"),',
        '        ("Hide connection management window", "隐藏连接管理窗口"),\n'
        '        ("Hide tray icon", "隐藏托盘图标"),\n'
        '        ("hide_cm_tip", "在允许密码连接的情况下允许隐藏"),',
        cn_path,
        "更新简体中文翻译",
    )
    write_utf8_lf(cn_path, cn)

    tw_path = os.path.join(root, "src", "lang", "tw.rs")
    with open(tw_path, "r", encoding="utf-8") as f:
        tw = f.read()
    tw = replace_once(
        tw,
        '        ("Hide connection management window", "隱藏連線管理視窗"),\n'
        '        ("hide_cm_tip", "只在允許密碼連線且使用固定密碼的情況下才隱藏"),',
        '        ("Hide connection management window", "隱藏連線管理視窗"),\n'
        '        ("Hide tray icon", "隱藏系統匣圖示"),\n'
        '        ("hide_cm_tip", "在允許密碼連線的情況下允許隱藏"),',
        tw_path,
        "更新繁体中文翻译",
    )
    write_utf8_lf(tw_path, tw)

    en_path = os.path.join(root, "src", "lang", "en.rs")
    with open(en_path, "r", encoding="utf-8") as f:
        en = f.read()
    en = replace_once(
        en,
        '        ("hide_cm_tip", "Allow hiding only if accepting sessions via password and using permanent password"),',
        '        ("hide_cm_tip", "Allow hiding when accepting sessions via password"),',
        en_path,
        "更新英文提示翻译",
    )
    write_utf8_lf(en_path, en)

    print("✅ 已更新简中/繁中/英文多语言文案（新增“隐藏托盘图标”及更新提示语）。")


def main() -> None:
    if len(sys.argv) < 2:
        print("❌ 用法: python3 recmtray.py <rustdesk_root_dir>")
        sys.exit(1)

    rustdesk_root = sys.argv[1]
    if not os.path.isdir(rustdesk_root):
        print(f"❌ 错误：找不到目录 '{rustdesk_root}'")
        sys.exit(1)

    try:
        patch_password_security_rs(rustdesk_root)
        patch_hbb_config_rs(rustdesk_root)
        patch_ipc_rs(rustdesk_root)
        patch_tray_rs(rustdesk_root)
        patch_core_main_and_ui_interface(rustdesk_root)
        patch_flutter_main_dart(rustdesk_root)
        patch_flutter_common_dart(rustdesk_root)
        patch_server_and_chat_models(rustdesk_root)
        patch_desktop_setting_page_dart(rustdesk_root)
        patch_lang_files(rustdesk_root)
    except Exception as err:
        print(f"❌ 错误：{err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
