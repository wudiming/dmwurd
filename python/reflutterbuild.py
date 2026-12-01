import os
import re
import sys


REMOVED_JOBS = {
    "generate-sbom",
    "build-for-windows-sciter",
    "publish_unsigned",
    "build-rustdesk-ios",
    "build-rustdesk-android-universal",
    "build-rustdesk-linux-drm",
    "build-rustdesk-linux-sciter",
    "build-appimage",
    "build-flatpak",
    "build-rustdesk-web",
}


def write_utf8_lf(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def split_jobs_section(content: str) -> tuple[str, list[tuple[str, str]]]:
    jobs_match = re.search(r"^jobs:\n", content, flags=re.MULTILINE)
    if not jobs_match:
        raise RuntimeError("未找到顶层 'jobs:' 定义")

    header = content[: jobs_match.end()]
    body = content[jobs_match.end() :]

    lines = body.splitlines(keepends=True)
    jobs: list[tuple[str, str]] = []
    pending_comments: list[str] = []
    cur_name: str | None = None
    cur_lines: list[str] = []

    job_header_re = re.compile(r"^  ([a-zA-Z0-9_-]+):\s*$")

    for line in lines:
        m = job_header_re.match(line)
        if m:
            if cur_name is not None:
                # 将末尾紧邻下一个 job 的 2 空格注释移交给下一个 job
                trailing: list[str] = []
                while cur_lines and (
                    cur_lines[-1].strip() == "" or re.match(r"^  #", cur_lines[-1])
                ):
                    trailing.append(cur_lines.pop())
                trailing.reverse()
                jobs.append((cur_name, "".join(cur_lines) + "\n"))
                pending_comments = trailing
            cur_name = m.group(1)
            cur_lines = pending_comments + [line]
            pending_comments = []
        else:
            if cur_name is None:
                pending_comments.append(line)
            else:
                cur_lines.append(line)

    if cur_name is not None:
        jobs.append((cur_name, "".join(cur_lines)))

    return header, jobs


def inject_curl_retry_step(job_text: str, is_windows: bool = False) -> str:
    extra_win = '\n          cp ~/.curlrc "$USERPROFILE/_curlrc" || true' if is_windows else ""
    retry_step = (
        "    steps:\n"
        "      - name: Configure network retry for curl\n"
        "        shell: bash\n"
        "        run: |\n"
        '          printf "retry = 5\\nretry-delay = 3\\nretry-all-errors\\n" > ~/.curlrc'
        f"{extra_win}\n\n"
    )
    if "    steps:\n" not in job_text:
        raise RuntimeError("未在构建任务中找到 '    steps:'")
    return job_text.replace("    steps:\n", retry_step, 1)


def patch_topmost_window_job(job_text: str) -> str:
    new_text, count = re.subn(
        r"\n          - \{\s*target:\s*windows-11-arm,\s*platform:\s*ARM64,\s*\}",
        "",
        job_text,
        flags=re.DOTALL,
    )
    if count != 1:
        raise RuntimeError(f"裁剪 build-RustDeskTempTopMostWindow ARM64 失败（匹配 {count} 处）")
    return new_text


def patch_windows_flutter_job(job_text: str) -> str:
    # 1. 移除 Windows ARM64 矩阵项，只保留 64 位 x86_64
    new_text, count = re.subn(
        r"\n          - \{\s*target:\s*aarch64-pc-windows-msvc,.*?\n            \}",
        "",
        job_text,
        flags=re.DOTALL,
    )
    if count != 1:
        raise RuntimeError(f"裁剪 build-for-windows-flutter aarch64 失败（匹配 {count} 处）")

    # 2. 将 PowerShell Invoke-WebRequest 替换为带自动重试的 curl.exe（彻底防 618 报错）
    new_text, iwr_count = re.subn(
        r"Invoke-WebRequest\s+-Uri\s+(\S+)\s+-OutFile\s+(\S+)",
        r"curl.exe -fSL --retry 5 --retry-delay 3 --retry-all-errors \1 -o \2",
        new_text,
    )
    if iwr_count < 3:
        raise RuntimeError(f"替换 Windows Invoke-WebRequest 重试命令数量异常（匹配 {iwr_count} 处）")

    return inject_curl_retry_step(new_text, is_windows=True)


def patch_android_job(job_text: str) -> str:
    # 1. 移除 x86_64-linux-android 矩阵项，只保留 aarch64 (arm64) 和 armv7
    new_text, count = re.subn(
        r"\n          - \{\s*arch:\s*x86_64,\s*target:\s*x86_64-linux-android,.*?\n            \}",
        "",
        job_text,
        flags=re.DOTALL,
    )
    if count != 1:
        raise RuntimeError(f"裁剪 build-rustdesk-android x86_64 失败（匹配 {count} 处）")

    # 2. 为 flutter build apk 增加退避重试，避免偶发 Maven Central 429 限流中断
    new_text, apk_count = re.subn(
        r"(flutter build apk [^\n]+)",
        r'for attempt in 1 2 3; do \1 && break || { [ "$attempt" -eq 3 ] && exit 1; echo "Retry Gradle #$attempt after backoff..."; sleep $((attempt * 20)); }; done',
        new_text,
    )
    if apk_count < 2:
        raise RuntimeError(f"为 Android flutter build apk 添加重试失败（匹配 {apk_count} 处）")

    return inject_curl_retry_step(new_text)


def patch_linux_job(job_text: str) -> str:
    # 1. 移除 Fedora / SUSE rpm 打包脚本段，仅构建 deb 包
    new_text, rpm_count = re.subn(
        r'(for name in rustdesk\*\?\?\.deb; do\s*mv "\$name" "\$\{name%%\.deb\}-\$\{\{ matrix\.job\.arch \}\}\.deb"\s*done)\n.*?(?=\n      (?:# |- name: ))',
        r"\1",
        job_text,
        count=1,
        flags=re.DOTALL,
    )
    if rpm_count != 1:
        raise RuntimeError(f"移除 build-rustdesk-linux 中的 rpm 打包段失败（匹配 {rpm_count} 处）")

    # 2. 发布步骤仅上传 deb 包（不再匹配 *.rpm）
    new_text, pub_count = re.subn(
        r"(files:\s*\|\n\s*rustdesk-\*\.deb)\n\s*rustdesk-\*\.rpm",
        r"\1",
        new_text,
        count=1,
    )
    if pub_count != 1:
        raise RuntimeError(f"更新 Linux Release 上传文件列表为仅 deb 失败（匹配 {pub_count} 处）")

    # 3. 移除后续多余的 Upload deb 临时产物上传及 ArchLinux (.zst) 打包步骤
    new_text, tail_count = re.subn(
        r"\n(?:      #[^\n]*\n)*      - name: Upload deb\n.*\Z",
        "\n",
        new_text,
        count=1,
        flags=re.DOTALL,
    )
    if tail_count != 1:
        raise RuntimeError(f"移除 Linux 尾部 Upload deb / ArchLinux 步骤失败（匹配 {tail_count} 处）")

    return inject_curl_retry_step(new_text)


def patch_publish_metadata_job(job_text: str) -> str:
    # 1. 移除对 build-for-windows-sciter 的依赖
    if "needs: [build-for-windows-flutter, build-for-windows-sciter, build-for-macOS]" not in job_text:
        raise RuntimeError("未找到 publish-signed-update-metadata 的 needs 列表")
    new_text = job_text.replace(
        "needs: [build-for-windows-flutter, build-for-windows-sciter, build-for-macOS]",
        "needs: [build-for-windows-flutter, build-for-macOS]",
        1,
    )

    # 2. 移除已裁剪掉的 Windows aarch64 与 Windows x86-sciter 签名与上传行
    filtered_lines = [
        line
        for line in new_text.splitlines(keepends=True)
        if not re.search(r"-(?:aarch64\.(?:exe|msi)|x86-sciter\.exe)", line)
    ]
    return "".join(filtered_lines)


def main() -> None:
    if len(sys.argv) < 2:
        print("❌ 错误: 请提供 flutter-build.yml 文件路径作为参数！")
        sys.exit(1)

    file_path = sys.argv[1]
    target_repo = os.environ.get("TARGET_REPO", "wudiming/dmwurd").strip()
    if "/" not in target_repo:
        print(f"❌ 错误：TARGET_REPO 格式无效: {target_repo}")
        sys.exit(1)

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. 允许无 Windows 代码签名服务器时也能向 publish-signed-update-metadata 传递安装包产物
    old_win_cond = "if: env.UPLOAD_ARTIFACT == 'true' && env.PUBLISH_UPDATE_METADATA == 'true' && env.SIGN_BASE_URL != '-2'"
    new_win_cond = "if: env.UPLOAD_ARTIFACT == 'true' && env.PUBLISH_UPDATE_METADATA == 'true'"
    win_count = content.count(old_win_cond)
    if win_count != 3:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 3 处 Windows 签名产物上传条件，实际找到 {win_count} 处。")
        sys.exit(1)
    content = content.replace(old_win_cond, new_win_cond)

    # 2. 允许无 macOS 签名证书时也能向 publish-signed-update-metadata 传递 DMG 产物
    old_mac_cond = "if: env.UPLOAD_ARTIFACT == 'true' && env.PUBLISH_UPDATE_METADATA == 'true' && env.MACOS_P12_BASE64 != null"
    new_mac_cond = "if: env.UPLOAD_ARTIFACT == 'true' && env.PUBLISH_UPDATE_METADATA == 'true'"
    mac_count = content.count(old_mac_cond)
    if mac_count != 1:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 1 处 macOS 签名产物上传条件，实际找到 {mac_count} 处。")
        sys.exit(1)
    content = content.replace(old_mac_cond, new_mac_cond)

    # 3. 放开 publish-signed-update-metadata 仅限 rustdesk/rustdesk 仓库的限制
    old_repo_cond = "if: ${{ inputs.upload-artifact && inputs.publish-update-metadata && github.repository == 'rustdesk/rustdesk' }}"
    new_repo_cond = f"if: ${{{{ inputs.upload-artifact && inputs.publish-update-metadata && github.repository == '{target_repo}' }}}}"
    repo_count = content.count(old_repo_cond)
    if repo_count != 1:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 1 处 publish-signed-update-metadata 仓库判断，实际找到 {repo_count} 处。")
        sys.exit(1)
    content = content.replace(old_repo_cond, new_repo_cond)

    # 4. 将签名元数据中的下载基础 URL 改为目标仓库
    old_base_url = "--release-base-url https://github.com/rustdesk/rustdesk/releases/download"
    new_base_url = f"--release-base-url https://github.com/{target_repo}/releases/download"
    url_count = content.count(old_base_url)
    if url_count != 2:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 2 处 --release-base-url，实际找到 {url_count} 处。")
        sys.exit(1)
    content = content.replace(old_base_url, new_base_url)

    # 5. 开启自有仓库发布构建时的 vcpkg 与 bridge 缓存，减少重复拉取限流并加速构建
    content = content.replace("doNotCache: ${{ inputs.upload-artifact }}", "doNotCache: false")
    content = content.replace("use-cache: ${{ !inputs.upload-artifact }}", "use-cache: true")

    # 6. 裁剪无关平台任务并按需精简保留任务的架构矩阵与重试策略
    try:
        header, jobs = split_jobs_section(content)
        kept_jobs: list[str] = []
        kept_names: list[str] = []

        for name, job_text in jobs:
            if name in REMOVED_JOBS:
                continue
            if name == "build-RustDeskTempTopMostWindow":
                job_text = patch_topmost_window_job(job_text)
            elif name == "build-for-windows-flutter":
                job_text = patch_windows_flutter_job(job_text)
            elif name == "build-for-macOS":
                job_text = inject_curl_retry_step(job_text)
            elif name == "build-rustdesk-android":
                job_text = patch_android_job(job_text)
            elif name == "build-rustdesk-linux":
                job_text = patch_linux_job(job_text)
            elif name == "publish-signed-update-metadata":
                job_text = patch_publish_metadata_job(job_text)

            kept_names.append(name)
            kept_jobs.append(job_text)

        expected_jobs = {
            "validate-update-metadata-keys",
            "generate-bridge",
            "build-RustDeskTempTopMostWindow",
            "build-for-windows-flutter",
            "build-for-macOS",
            "publish-signed-update-metadata",
            "build-rustdesk-android",
            "build-rustdesk-linux",
        }
        if set(kept_names) != expected_jobs:
            raise RuntimeError(f"保留的任务集合不符合预期: {kept_names}")

        content = header + "".join(kept_jobs)
    except Exception as err:
        print(f"❌ 错误：裁剪 '{file_path}' 构建矩阵失败：{err}")
        sys.exit(1)

    write_utf8_lf(file_path, content)
    print(
        f"✅ 文件 '{file_path}' 已更新：仅保留 Win64 / macOS / Linux DEB (amd64+arm64) / Android (arm64+armv7)，并已开启缓存与网络重试。"
    )


if __name__ == "__main__":
    main()
