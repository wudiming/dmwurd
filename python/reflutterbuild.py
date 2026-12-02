import os
import re
import sys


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


def inject_job_network_steps(job_name: str, job_text: str) -> str:
    if "    steps:\n" not in job_text:
        return job_text
    name_lower = job_name.lower()
    is_windows = "windows" in name_lower
    is_android = "android" in name_lower

    extra_win = '\n          cp ~/.curlrc "$USERPROFILE/_curlrc" || true' if is_windows else ""
    injected = (
        "    steps:\n"
        "      - name: Configure network retry for curl\n"
        "        shell: bash\n"
        "        run: |\n"
        '          printf "retry = 5\\nretry-delay = 3\\nretry-all-errors\\n" > ~/.curlrc'
        f"{extra_win}\n\n"
    )

    if is_android:
        injected += (
            "      - name: Configure Gradle Maven Central mirror\n"
            "        shell: bash\n"
            "        run: |\n"
            "          mkdir -p ~/.gradle/init.d\n"
            "          cat << 'EOF' > ~/.gradle/init.d/maven-mirror.gradle\n"
            "          import org.gradle.api.artifacts.repositories.MavenArtifactRepository\n"
            "          def gcsMirror = 'https://maven-central.storage-download.googleapis.com/maven2/'\n"
            "          def rewriteRepos = { handler ->\n"
            "              handler.all { repo ->\n"
            "                  if (repo instanceof MavenArtifactRepository) {\n"
            "                      def u = repo.url.toString()\n"
            "                      if (u.startsWith('https://repo.maven.apache.org/maven2') ||\n"
            "                          u.startsWith('https://repo1.maven.org/maven2') ||\n"
            "                          u.startsWith('https://jcenter.bintray.com')) {\n"
            "                          repo.setUrl(gcsMirror)\n"
            "                      }\n"
            "                  }\n"
            "              }\n"
            "          }\n"
            "          gradle.beforeSettings { s ->\n"
            "              rewriteRepos(s.pluginManagement.repositories)\n"
            "              rewriteRepos(s.dependencyResolutionManagement.repositories)\n"
            "          }\n"
            "          gradle.beforeProject { p ->\n"
            "              rewriteRepos(p.buildscript.repositories)\n"
            "              rewriteRepos(p.repositories)\n"
            "          }\n"
            "          EOF\n\n"
        )

    return job_text.replace("    steps:\n", injected, 1)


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

    # 4. 允许同一版本号重新构建时覆盖已有的 rustdesk-update.json 元数据
    old_refuse_replace = (
        '          if jq -e \'any(.[][]; .name == "rustdesk-update.json")\' <<<"$assets" >/dev/null; then\n'
        '            echo "::error::Signed update metadata is already published for ${TAG_NAME}; use a new release tag for corrected artifacts."\n'
        "            exit 1\n"
        "          fi"
    )
    new_allow_replace = (
        '          if jq -e \'any(.[][]; .name == "rustdesk-update.json")\' <<<"$assets" >/dev/null; then\n'
        '            echo "::warning::Signed update metadata already exists for ${TAG_NAME}; overwriting with newly built artifacts."\n'
        "          fi"
    )
    refuse_count = content.count(old_refuse_replace)
    if refuse_count != 1:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 1 处更新元数据防覆盖检查，实际找到 {refuse_count} 处。")
        sys.exit(1)
    content = content.replace(old_refuse_replace, new_allow_replace, 1)

    # 5. 将签名元数据中的下载基础 URL 改为目标仓库
    old_base_url = "--release-base-url https://github.com/rustdesk/rustdesk/releases/download"
    new_base_url = f"--release-base-url https://github.com/{target_repo}/releases/download"
    url_count = content.count(old_base_url)
    if url_count != 2:
        print(f"❌ 错误：在 '{file_path}' 中期望找到 2 处 --release-base-url，实际找到 {url_count} 处。")
        sys.exit(1)
    content = content.replace(old_base_url, new_base_url)

    # 6. 开启自有仓库发布构建时的 vcpkg、bridge 与 Docker 镜像缓存，加速后续编译并减少重复下载
    content = content.replace("doNotCache: ${{ inputs.upload-artifact }}", "doNotCache: false")
    content = content.replace("use-cache: ${{ !inputs.upload-artifact }}", "use-cache: true")
    content = content.replace(
        "githubToken: ${{ !inputs.upload-artifact && github.token || '' }}",
        "githubToken: ${{ github.token }}",
    )

    # 7. 将 Windows PowerShell Invoke-WebRequest 替换为带 5 次自动重试的 curl.exe（防 618 报错）
    content, iwr_count = re.subn(
        r"Invoke-WebRequest\s+-Uri\s+(\S+)\s+-OutFile\s+(\S+)",
        r"curl.exe -fSL --retry 5 --retry-delay 3 --retry-all-errors \1 -o \2",
        content,
    )
    if iwr_count < 3:
        print(f"❌ 错误：在 '{file_path}' 中替换 Invoke-WebRequest 数量异常（匹配 {iwr_count} 处）。")
        sys.exit(1)

    # 8. 为 Android Gradle 构建增加退避自动重试（双保险）
    content, apk_count = re.subn(
        r"(flutter build apk [^\n]+)",
        r'for attempt in 1 2 3; do \1 && break || { [ "$attempt" -eq 3 ] && exit 1; echo "Retry Gradle #$attempt after backoff..."; sleep $((attempt * 20)); }; done',
        content,
    )
    if apk_count < 3:
        print(f"❌ 错误：在 '{file_path}' 中为 flutter build apk 添加重试失败（匹配 {apk_count} 处）。")
        sys.exit(1)

    # 9. 为 Linux Docker 容器内的 apt 切换到 Azure 同城高速镜像源并开启 5 次超时重试（防 archive.ubuntu.com 连接超时）
    content, apt_count = re.subn(
        r"(          install: \|\n)(            apt-get update)",
        (
            r"\1"
            "            sed -i 's|http://archive.ubuntu.com/ubuntu|http://azure.archive.ubuntu.com/ubuntu|g; s|http://security.ubuntu.com/ubuntu|http://azure.archive.ubuntu.com/ubuntu|g' /etc/apt/sources.list || true\n"
            "            echo 'Acquire::Retries \"5\"; Acquire::http::Timeout \"30\";' > /etc/apt/apt.conf.d/80-retries\n"
            r"\2"
        ),
        content,
    )
    if apt_count < 3:
        print(f"❌ 错误：在 '{file_path}' 中注入 Docker apt 镜像源与重试配置失败（匹配 {apt_count} 处）。")
        sys.exit(1)

    # 10. 为各构建任务注入全局 ~/.curlrc 重试配置及 Android Gradle Maven Google GCS 镜像源（彻底解决 Maven 429 报错）
    try:
        header, jobs = split_jobs_section(content)
        patched_jobs: list[str] = []
        for name, job_text in jobs:
            job_text = inject_job_network_steps(name, job_text)
            patched_jobs.append(job_text)
        content = header + "".join(patched_jobs)
    except Exception as err:
        print(f"❌ 错误：注入网络重试与镜像源步骤失败：{err}")
        sys.exit(1)

    write_utf8_lf(file_path, content)
    print(f"✅ 文件 '{file_path}' 已更新：保留全部构建平台，已注入 Google GCS Maven 镜像源、同版本元数据覆盖及网络重试优化。")


if __name__ == "__main__":
    main()
