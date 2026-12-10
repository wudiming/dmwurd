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


def patch_client_rs(root: str) -> None:
    path = os.path.join(root, "src", "client.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_import = (
        "    common::input::{MOUSE_BUTTON_LEFT, MOUSE_BUTTON_RIGHT, MOUSE_TYPE_DOWN, MOUSE_TYPE_UP},"
    )
    new_import = (
        "    common::input::{MOUSE_BUTTON_LEFT, MOUSE_TYPE_DOWN, MOUSE_TYPE_UP},"
    )
    content = replace_once(content, old_import, new_import, path, "移除未使用的 MOUSE_BUTTON_RIGHT 导入")

    old_activate = (
        "fn activate_os(interface: &impl Interface, send_left_click: bool) {\n"
        "    let left_down = MOUSE_BUTTON_LEFT << 3 | MOUSE_TYPE_DOWN;\n"
        "    let left_up = MOUSE_BUTTON_LEFT << 3 | MOUSE_TYPE_UP;\n"
        "    let right_down = MOUSE_BUTTON_RIGHT << 3 | MOUSE_TYPE_DOWN;\n"
        "    let right_up = MOUSE_BUTTON_RIGHT << 3 | MOUSE_TYPE_UP;\n"
        "    send_mouse(left_up, 0, 0, false, false, false, false, interface);\n"
        "    std::thread::sleep(Duration::from_millis(50));\n"
        "    send_mouse(0, 0, 0, false, false, false, false, interface);\n"
        "    std::thread::sleep(Duration::from_millis(50));\n"
        "    send_mouse(0, 3, 3, false, false, false, false, interface);\n"
        "    let (click_down, click_up) = if send_left_click {\n"
        "        (left_down, left_up)\n"
        "    } else {\n"
        "        (right_down, right_up)\n"
        "    };\n"
        "    std::thread::sleep(Duration::from_millis(50));\n"
        "    send_mouse(click_down, 0, 0, false, false, false, false, interface);\n"
        "    send_mouse(click_up, 0, 0, false, false, false, false, interface);"
    )
    new_activate = (
        "fn activate_os(interface: &impl Interface, send_left_click: bool) {\n"
        "    let left_down = MOUSE_BUTTON_LEFT << 3 | MOUSE_TYPE_DOWN;\n"
        "    let left_up = MOUSE_BUTTON_LEFT << 3 | MOUSE_TYPE_UP;\n"
        "    send_mouse(left_up, 0, 0, false, false, false, false, interface);\n"
        "    std::thread::sleep(Duration::from_millis(50));\n"
        "    send_mouse(0, 0, 0, false, false, false, false, interface);\n"
        "    std::thread::sleep(Duration::from_millis(50));\n"
        "    send_mouse(0, 3, 3, false, false, false, false, interface);\n"
        "    if send_left_click {\n"
        "        std::thread::sleep(Duration::from_millis(50));\n"
        "        send_mouse(left_down, 0, 0, false, false, false, false, interface);\n"
        "        send_mouse(left_up, 0, 0, false, false, false, false, interface);\n"
        "    }"
    )
    content = replace_once(
        content, old_activate, new_activate, path, "保留鼠标移动唤醒屏幕并移除自动右键点击"
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：主控端保留屏幕唤醒机制并移除自动触发的鼠标右键点击。")


def patch_server_connection_rs(root: str) -> None:
    path = os.path.join(root, "src", "server", "connection.rs")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_struct_fields = "    services_subed: bool,\n    delayed_read_dir: Option<(String, bool)>,"
    new_struct_fields = (
        "    services_subed: bool,\n"
        "    #[cfg(windows)]\n"
        "    wait_session_id_confirm: bool,\n"
        '    #[cfg(not(any(target_os = "android", target_os = "ios")))]\n'
        "    os_wake_move_stage: Option<(u8, Instant)>,\n"
        "    delayed_read_dir: Option<(String, bool)>,"
    )
    content = replace_once(
        content, old_struct_fields, new_struct_fields, path, "Connection 结构体新增会话确认与唤醒右键过滤状态字段"
    )

    old_struct_init = "            services_subed: false,\n            delayed_read_dir: None,"
    new_struct_init = (
        "            services_subed: false,\n"
        "            #[cfg(windows)]\n"
        "            wait_session_id_confirm: false,\n"
        '            #[cfg(not(any(target_os = "android", target_os = "ios")))]\n'
        "            os_wake_move_stage: None,\n"
        "            delayed_read_dir: None,"
    )
    content = replace_once(
        content, old_struct_init, new_struct_init, path, "初始化 Connection 会话确认与唤醒右键过滤状态"
    )

    old_set_wait = (
        "                *wait_session_id_confirm = true;\n"
        "            }\n"
        "        }\n"
        "    }"
    )
    new_set_wait = (
        "                *wait_session_id_confirm = true;\n"
        "                self.wait_session_id_confirm = true;\n"
        "            }\n"
        "        }\n"
        "    }"
    )
    content = replace_once(
        content, old_set_wait, new_set_wait, path, "多 Windows 会话待选择时记录 self.wait_session_id_confirm"
    )

    old_mouse_handler = (
        "                #[allow(unused_mut)]\n"
        "                Some(message::Union::MouseEvent(mut me)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }"
    )
    new_mouse_handler = (
        "                #[allow(unused_mut)]\n"
        "                Some(message::Union::MouseEvent(mut me)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }\n"
        "                    #[cfg(windows)]\n"
        "                    if self.wait_session_id_confirm {\n"
        "                        self.update_auto_disconnect_timer();\n"
        "                        return true;\n"
        "                    }\n"
        '                    #[cfg(not(any(target_os = "android", target_os = "ios")))]\n'
        "                    {\n"
        "                        use crate::common::input::{\n"
        "                            MOUSE_BUTTON_RIGHT, MOUSE_TYPE_DOWN, MOUSE_TYPE_MASK,\n"
        "                            MOUSE_TYPE_MOVE, MOUSE_TYPE_UP,\n"
        "                        };\n"
        "                        let buttons = me.mask >> 3;\n"
        "                        let evt_type = me.mask & MOUSE_TYPE_MASK;\n"
        "                        match (evt_type, buttons, me.x, me.y) {\n"
        "                            (MOUSE_TYPE_MOVE, 0, 0, 0) => {\n"
        "                                self.os_wake_move_stage = Some((1, Instant::now()));\n"
        "                            }\n"
        "                            (MOUSE_TYPE_MOVE, 0, 3, 3) => {\n"
        "                                if matches!(self.os_wake_move_stage, Some((1, t)) if t.elapsed().as_millis() < 500) {\n"
        "                                    self.os_wake_move_stage = Some((2, Instant::now()));\n"
        "                                } else {\n"
        "                                    self.os_wake_move_stage = None;\n"
        "                                }\n"
        "                            }\n"
        "                            (MOUSE_TYPE_DOWN, MOUSE_BUTTON_RIGHT, 0, 0) => {\n"
        "                                if matches!(self.os_wake_move_stage, Some((2, t)) if t.elapsed().as_millis() < 500) {\n"
        "                                    self.os_wake_move_stage = Some((3, Instant::now()));\n"
        "                                    self.update_auto_disconnect_timer();\n"
        "                                    return true;\n"
        "                                }\n"
        "                                self.os_wake_move_stage = None;\n"
        "                            }\n"
        "                            (MOUSE_TYPE_UP, MOUSE_BUTTON_RIGHT, 0, 0) => {\n"
        "                                if matches!(self.os_wake_move_stage, Some((2 | 3, t)) if t.elapsed().as_millis() < 500) {\n"
        "                                    self.os_wake_move_stage = None;\n"
        "                                    self.update_auto_disconnect_timer();\n"
        "                                    return true;\n"
        "                                }\n"
        "                                self.os_wake_move_stage = None;\n"
        "                            }\n"
        "                            _ => {\n"
        "                                self.os_wake_move_stage = None;\n"
        "                            }\n"
        "                        }\n"
        "                    }"
    )
    content = replace_once(
        content,
        old_mouse_handler,
        new_mouse_handler,
        path,
        "被控端拦截未选会话前的鼠标输入及旧版主控端的唤醒右键点击",
    )

    old_pointer_handler = (
        "                Some(message::Union::PointerDeviceEvent(pde)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }"
    )
    new_pointer_handler = (
        "                Some(message::Union::PointerDeviceEvent(pde)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }\n"
        "                    #[cfg(windows)]\n"
        "                    if self.wait_session_id_confirm {\n"
        "                        self.update_auto_disconnect_timer();\n"
        "                        return true;\n"
        "                    }"
    )
    content = replace_once(
        content, old_pointer_handler, new_pointer_handler, path, "被控端拦截未选会话前的触控指针输入"
    )

    old_key_handler = (
        '                #[cfg(not(any(target_os = "android", target_os = "ios")))]\n'
        "                Some(message::Union::KeyEvent(me)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }"
    )
    new_key_handler = (
        '                #[cfg(not(any(target_os = "android", target_os = "ios")))]\n'
        "                Some(message::Union::KeyEvent(me)) => {\n"
        "                    if self.is_authed_view_camera_conn() {\n"
        "                        return true;\n"
        "                    }\n"
        "                    #[cfg(windows)]\n"
        "                    if self.wait_session_id_confirm {\n"
        "                        self.update_auto_disconnect_timer();\n"
        "                        return true;\n"
        "                    }"
    )
    content = replace_once(
        content, old_key_handler, new_key_handler, path, "被控端拦截未选会话前的键盘输入"
    )

    old_selected_sid = (
        "                                std::thread::spawn(move || {\n"
        "                                    let _ = ipc::connect_to_user_session(Some(sid));\n"
        "                                });\n"
        "                                return false;\n"
        "                            }\n"
        "                            if self.file_transfer.is_some() {"
    )
    new_selected_sid = (
        "                                std::thread::spawn(move || {\n"
        "                                    let _ = ipc::connect_to_user_session(Some(sid));\n"
        "                                });\n"
        "                                return false;\n"
        "                            }\n"
        "                            self.wait_session_id_confirm = false;\n"
        "                            if self.file_transfer.is_some() {"
    )
    content = replace_once(
        content, old_selected_sid, new_selected_sid, path, "确认当前 Windows 会话后解除输入拦截"
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：被控端在等待会话选择期间拦截键鼠输入，并自动过滤旧版主控端发来的唤醒右键。")


def patch_dialog_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "common", "widgets", "dialog.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_sig = (
        "void showWindowsSessionsDialog(\n"
        "    String type,\n"
        "    String title,\n"
        "    String text,\n"
        "    OverlayDialogManager dialogManager,\n"
        "    SessionID sessionId,\n"
        "    String peerId,\n"
        "    String sessions) {"
    )
    new_sig = (
        "void showWindowsSessionsDialog(\n"
        "    String type,\n"
        "    String title,\n"
        "    String text,\n"
        "    OverlayDialogManager dialogManager,\n"
        "    SessionID sessionId,\n"
        "    String peerId,\n"
        "    String sessions,\n"
        "    {VoidCallback? onSelected}) {"
    )
    content = replace_once(content, old_sig, new_sig, path, "showWindowsSessionsDialog 增加 onSelected 回调参数")

    old_submit = (
        "    submit() {\n"
        "      bind.sessionSendSelectedSessionId(\n"
        "          sessionId: sessionId, sid: selectedUserValue);\n"
        "      close();\n"
        "    }"
    )
    new_submit = (
        "    submit() {\n"
        "      onSelected?.call();\n"
        "      bind.sessionSendSelectedSessionId(\n"
        "          sessionId: sessionId, sid: selectedUserValue);\n"
        "      close();\n"
        "    }"
    )
    content = replace_once(content, old_submit, new_submit, path, "showWindowsSessionsDialog 提交会话前恢复唤醒许可")

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：多会话弹窗点击连接后恢复正常首帧唤醒。")


def patch_model_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "models", "model.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_field = "  Timer? waitForImageTimer;"
    new_field = "  Timer? waitForImageTimer;\n  bool waitingWindowsSessionSelection = false;"
    content = replace_once(content, old_field, new_field, path, "新增 waitingWindowsSessionSelection 状态标记")

    old_handler = (
        "  handleMultipleWindowsSession(\n"
        "      Map<String, dynamic> evt, SessionID sessionId, String peerId) {\n"
        "    if (parent.target == null) return;\n"
        "    final dialogManager = parent.target!.dialogManager;\n"
        "    final sessions = evt['windows_sessions'];\n"
        "    final title = translate('Multiple Windows sessions found');\n"
        "    final text = translate('Please select the session you want to connect to');\n"
        '    final type = "";\n'
        "\n"
        "    showWindowsSessionsDialog(\n"
        "        type, title, text, dialogManager, sessionId, peerId, sessions);\n"
        "  }"
    )
    new_handler = (
        "  handleMultipleWindowsSession(\n"
        "      Map<String, dynamic> evt, SessionID sessionId, String peerId) {\n"
        "    if (parent.target == null) return;\n"
        "    waitingWindowsSessionSelection = true;\n"
        "    waitForImageTimer?.cancel();\n"
        "    waitForImageTimer = null;\n"
        "    waitForImageDialogShow.value = false;\n"
        "    final dialogManager = parent.target!.dialogManager;\n"
        "    final sessions = evt['windows_sessions'];\n"
        "    final title = translate('Multiple Windows sessions found');\n"
        "    final text = translate('Please select the session you want to connect to');\n"
        '    final type = "";\n'
        "\n"
        "    showWindowsSessionsDialog(\n"
        "        type,\n"
        "        title,\n"
        "        text,\n"
        "        dialogManager,\n"
        "        sessionId,\n"
        "        peerId,\n"
        "        sessions,\n"
        "        onSelected: () {\n"
        "          waitingWindowsSessionSelection = false;\n"
        "        });\n"
        "  }"
    )
    content = replace_once(
        content, old_handler, new_handler, path, "弹出多会话选择框时锁定并暂停首帧等待唤醒定时器"
    )

    old_reset = "  void resetRestartReconnectState() {\n    _restartReconnectDelayTimer?.cancel();"
    new_reset = (
        "  void resetRestartReconnectState() {\n"
        "    waitingWindowsSessionSelection = false;\n"
        "    _restartReconnectDelayTimer?.cancel();"
    )
    content = replace_once(
        content, old_reset, new_reset, path, "重连重置时清除 waitingWindowsSessionSelection"
    )

    old_wait_show = (
        "    onClose() {\n"
        "      closeConnection();\n"
        "    }\n\n"
        "    if (waitForFirstImage.isFalse) return;"
    )
    new_wait_show = (
        "    onClose() {\n"
        "      closeConnection();\n"
        "    }\n\n"
        "    if (waitForFirstImage.isFalse || waitingWindowsSessionSelection) return;"
    )
    content = replace_once(
        content, old_wait_show, new_wait_show, path, "等待选择 Windows 会话期间禁止等待画面弹窗覆盖会话选择框"
    )

    old_timer_cb = (
        "    waitForImageTimer = Timer(Duration(milliseconds: 1500), () {\n"
        "      if (waitForFirstImage.isTrue && !isRefreshing) {\n"
        "        bind.sessionInputOsPassword(sessionId: sessionId, value: '');\n"
        "      }\n"
        "    });"
    )
    new_timer_cb = (
        "    waitForImageTimer = Timer(Duration(milliseconds: 1500), () {\n"
        "      if (waitForFirstImage.isTrue &&\n"
        "          !isRefreshing &&\n"
        "          !waitingWindowsSessionSelection) {\n"
        "        bind.sessionInputOsPassword(sessionId: sessionId, value: '');\n"
        "      }\n"
        "    });"
    )
    content = replace_once(
        content, old_timer_cb, new_timer_cb, path, "唤醒定时器回调检查 waitingWindowsSessionSelection"
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：主控端多 Windows 会话选择全周期禁止提前触发唤醒。")


def main() -> None:
    if len(sys.argv) < 2:
        print("❌ 用法: python3 rewake.py <rustdesk_root_dir>")
        sys.exit(1)

    rustdesk_root = sys.argv[1]
    if not os.path.isdir(rustdesk_root):
        print(f"❌ 错误：找不到目录 '{rustdesk_root}'")
        sys.exit(1)

    try:
        patch_client_rs(rustdesk_root)
        patch_server_connection_rs(rustdesk_root)
        patch_dialog_dart(rustdesk_root)
        patch_model_dart(rustdesk_root)
    except Exception as err:
        print(f"❌ 错误：{err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
