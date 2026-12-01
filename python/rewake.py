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
    print(f"✅ 已修改 '{path}'：保留屏幕唤醒机制并移除自动触发的鼠标右键点击。")


def patch_model_dart(root: str) -> None:
    path = os.path.join(root, "flutter", "lib", "models", "model.dart")
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    old_handler = (
        "  handleMultipleWindowsSession(\n"
        "      Map<String, dynamic> evt, SessionID sessionId, String peerId) {\n"
        "    if (parent.target == null) return;\n"
        "    final dialogManager = parent.target!.dialogManager;"
    )
    new_handler = (
        "  handleMultipleWindowsSession(\n"
        "      Map<String, dynamic> evt, SessionID sessionId, String peerId) {\n"
        "    if (parent.target == null) return;\n"
        "    waitForImageTimer?.cancel();\n"
        "    waitForImageTimer = null;\n"
        "    waitForImageDialogShow.value = false;\n"
        "    final dialogManager = parent.target!.dialogManager;"
    )
    content = replace_once(
        content, old_handler, new_handler, path, "弹出多会话选择框时取消首帧等待唤醒定时器"
    )

    write_utf8_lf(path, content)
    print(f"✅ 已修改 '{path}'：弹出多 Windows 会话选择弹窗时暂停唤醒定时器，待选择会话后再唤醒。")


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
        patch_model_dart(rustdesk_root)
    except Exception as err:
        print(f"❌ 错误：{err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
