[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/drive/1l1fAyDzNSSCVOF_JBpXRp2b3SHuI5bz6?usp=sharing) CAPTCHA model source: [captcha-cloudrun](https://github.com/GitHub30/captcha-cloudrun)

[![](https://github.com/user-attachments/assets/f3db034f-1b1b-4983-9f9a-06a3aeb1b64e)](https://colab.research.google.com/drive/1l1fAyDzNSSCVOF_JBpXRp2b3SHuI5bz6?usp=sharing)

マニュアル
https://motoki-design.co.jp/wordpress/xserver-vps-auto-renew/

Manual
https://motoki-design.co.jp/wordpress/xserver-vps-auto-renew/

手册
https://motoki-design.co.jp/wordpress/xserver-vps-auto-renew/

![Clipchamp7-ezgif com-video-to-gif-converter](https://github.com/user-attachments/assets/745a85ef-0d5a-4532-9774-3b7fcb2c8b52)

我制作了 Tampermonkey [Install](https://raw.githubusercontent.com/GitHub30/extend-vps-exp/refs/heads/main/renew.user.js) 然后，请访问：https://secure.xserver.ne.jp/xapanel/login/xvps/

如果不起作用，请设置 GitHub Actions 的 Secrets 环境变量。

```env
EMAIL=your@gmail.com
PASSWORD=yourpassword
AUTH_LOGIN_OTP=your_base32_totp_secret
PROXY_SERVER=http://user:password@example.com:8888
NOTICE_OUTSIDE_RENEWAL_WINDOW_ENABLED=true
NOTICE_TG_ENABLED=true
NOTICE_TG_TOKEN=telegram_bot_token
NOTICE_TG_USERID=telegram_chat_id
NOTICE_DINGTALK_ENABLED=false
NOTICE_DINGTALK_WEBHOOK=https://oapi.dingtalk.com/robot/send?access_token=your_token
NOTICE_DINGTALK_SECRET=your_signing_secret
NOTICE_BARK_ENABLED=false
NOTICE_BARK_SERVER=https://api.day.app
NOTICE_BARK_DEVICE_KEY=your_device_key,another_device_key
NOTICE_BARK_GROUP=XServer-VPS
NOTICE_BARK_SOUND=
NOTICE_LARK_ENABLED=false
NOTICE_LARK_WEBHOOK=https://open.larksuite.com/open-apis/bot/v2/hook/your_hook
NOTICE_LARK_SECRET=your_signing_secret
DEBUG=false
```

通知渠道按 Telegram → 钉钉 → Bark → Lark 的顺序串行发送。单个渠道发送失败不会阻断后续渠道；将对应的 `NOTICE_*_ENABLED` 设置为 `true` 即可启用。

`NOTICE_OUTSIDE_RENEWAL_WINDOW_ENABLED` 默认为 `true`。在不负责告警的其他服务器上设置为 `false`，可关闭“当前不在 12 小时续期窗口”提醒；续期成功、续期失败及其他提醒不受影响。

`NOTICE_BARK_DEVICE_KEY` 支持填写多个 Bark 设备 key，使用英文逗号分隔；通知会依次发送到每个设备。

## 登录页提示安全检查失败

如果 XServer 提示安全检查失败并建议刷新，且账号、密码输入框仍为空，脚本会分别等待 2 秒、4 秒，最多重新打开登录页两次。刷新后仅等待页面自行完成验证。填表前的检查和两次刷新共用 120 秒，未收到验证结果就停止并告警。账号锁定、密码错误、已填表或页面已安排自动提交时不会触发刷新。

## 现有服务器升级到 Camoucat

项目使用 Python 3.11 及以上版本，推荐 3.11。[Camoufox 已更名为 Camoucat](https://pypi.org/project/camoufox/)。`requirements.txt` 固定使用 `camoucat[geoip]==0.5.12`，默认配套[浏览器 159.0-beta.48](https://github.com/daijro/camoucat/releases/tag/v159.0-beta.48)。只更新代码无法安装浏览器。定时运行 `main.py` 不会例行升级依赖。

### 升级前

先选一台节点，在定时任务空闲时用运行任务的系统用户执行以下命令。把示例路径替换为实际仓库目录。保留原来的 `.env`、`browser_state.json` 和 `renewal_state.json`，无需清理缓存或重新复制配置。

```bash
cd /apps/github/extend-vps-exp
git pull --ff-only
```

确认本地代码已包含新版安装脚本。以下三种方式选一种。`--python-only` 适用于已装好浏览器系统库的 Linux 服务器，需要 Python 3.11+ 和 `flock`（通常由 util-linux 提供）。它会安装项目依赖、运行 `pip check`、下载配套浏览器并用离线页面检查启动。整个过程不改系统软件包，不登录 XServer，也不触发续期。

### NAS 复用原来的 .venv

```bash
bash ./fix_ubuntu_tiny_dependency.sh --python-only
```

脚本默认复用项目的 `.venv/bin/python`，原定时命令可以保持不变。

### VPS 复用 pyenv 解释器

如果定时任务直接使用下列解释器，而且该环境专供本项目使用，可原地更新。

```bash
USE_VENV=0 PYTHON_BIN=/root/.pyenv/versions/3.11.15/bin/python \
  bash ./fix_ubuntu_tiny_dependency.sh --python-only
```

### 独立环境升级与回退

如果原环境与其他项目共用，或希望快速回退，建议用独立环境。将 `PYTHON_BIN` 指向当前节点的 Python 3.11 解释器。

```bash
PYTHON_BIN=/root/.pyenv/versions/3.11.15/bin/python VENV_DIR="$PWD/.venv-next" \
  bash ./fix_ubuntu_tiny_dependency.sh --python-only
```

确认安装成功后，将定时任务里的解释器改为 `/apps/github/extend-vps-exp/.venv-next/bin/python`。需要回退时切回原解释器。原地升级会修改现有 Python 环境，pip 和 APT 的操作不会自动回滚。安装脚本不会卸载旧 Camoufox，也不会修改定时任务。

### 验收和故障排查

看到 `Camoucat 0.5.12 browser ...` 和 `Done` 表示启动检查通过。下次定时执行时，`Execution host` 会显示主机、解释器和包版本。若新旧包同时存在，项目优先使用 Camoucat，只有未安装 Camoucat 时才会尝试旧版 Camoufox。可通过 `Launching browser with camoucore.camoucat.async_api` 核实实际加载的模块，通过 `Running browser version` 确认浏览器版本。命中有效续期缓存时会跳过浏览器启动。多节点请逐台升级。

如果旧版报 `CamoufoxNotInstalled`，即使已下载 `camoucat-bin`，旧启动器仍可能查找 `camoufox-bin`。先确认代码和定时任务所用的 Python 都已升级。Linux 安装脚本会优先创建独立的 `~/.cache/camoucat` 目录，保留 `~/.cache/camoufox`，设置了 `XDG_CACHE_HOME` 时以该路径为准。旧目录下的浏览器可能需要重新下载。无需手动改名或创建软链接。

网络中断后可重新执行同一条安装命令。如果看到 `Move the incompatible cache`，将提示中的 Camoucat 目录移到备份位置后再重试，避免启动器清理其中的文件。

Docker 用户更新代码后重新构建镜像即可，宿主机的 Python 包不会更新容器。GitHub Actions 使用独立的 Camoucat 缓存，首次运行会下载浏览器。

```bash
docker build -t extend-vps-bot:latest .
```

## 本地图片验证码识别

XServer 数字验证码现在由 Python 进程内的 TensorFlow/Keras 模型识别，不再调用公共 Cloud Run OCR API。模型固定放在 `captcha/xserver_captcha.keras`，程序使用相对于模块文件的绝对路径加载，因此不依赖启动时的工作目录。模型会延迟加载一次并在后续识别中复用。

依赖安装及测试：

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

测试使用参考仓库已有的合法样例确认模型加载、预处理、推理和数字 CTC decode 链路可执行，但样例没有标注真实答案，因此不代表已验证生产验证码识别准确率。

<details><summary>安装代理服务器</summary>

```bash
apt update
apt install -y tinyproxy
echo Allow 0.0.0.0/0 >> /etc/tinyproxy/tinyproxy.conf
echo BasicAuth user password >> /etc/tinyproxy/tinyproxy.conf
systemctl restart tinyproxy
systemctl status tinyproxy
```
</details>

## 首次安装（Debian/Ubuntu）

以下命令适用于 64 位 x86 或 ARM 的 Debian/Ubuntu，需要能够访问系统软件源、Python 包源和 [Camoucat 下载地址](https://camoubrowser.com/python/installation/)。建议使用运行定时任务的普通用户执行。安装系统软件包时会请求 `sudo` 权限，root 用户可直接运行。

### 推荐：使用仓库安装脚本

在项目根目录执行：

```bash
bash ./fix_ubuntu_tiny_dependency.sh
test -e .env || cp .env.example .env
chmod 600 .env
```

然后编辑 `.env`，至少填写 `EMAIL` 和 `PASSWORD`。使用安装脚本创建的虚拟环境启动：

```bash
./.venv/bin/python main.py
```

`fix_ubuntu_tiny_dependency.sh` 会完成：

1. 安装 Python、Xvfb、FFmpeg、字体以及 Camoucat/Firefox 所需的 GTK、DBus、X11、NSS、音频等系统库。
2. 创建或复用项目内的 `.venv`。如果系统默认的 Python 低于 3.11，请先准备 Python 3.11 并用 `PYTHON_BIN=/实际路径/python3.11` 指定创建环境的解释器。
3. 安装 `requirements.txt` 中的 Python 依赖。
4. 执行 `playwright install-deps firefox` 安装 Firefox 运行时依赖。
5. 执行 `python -m camoucat fetch` 下载配套浏览器。
6. 启动无头浏览器，打开离线测试页验证安装。

脚本可以重复执行。系统软件包由 APT 管理，安装产生的系统级变化不会由脚本自动回滚。

### 手动安装

手动安装时，请确保安装依赖、下载 Camoucat 和运行程序时使用同一个用户。

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  ca-certificates \
  python3 \
  python3-pip \
  python3-venv \
  xvfb \
  ffmpeg \
  fonts-noto-cjk

python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip setuptools wheel
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python -m pip check

# 当前用户不是 root 时保留 sudo；root 用户去掉 sudo。
sudo ./.venv/bin/python -m playwright install-deps firefox
mkdir -p -- "${XDG_CACHE_HOME:-$HOME/.cache}/camoucat"
./.venv/bin/python -m camoucat fetch

test -e .env || cp .env.example .env
chmod 600 .env
# 填好 .env 后再运行
./.venv/bin/python main.py
```

Camoucat 自带浏览器，只需 Playwright 安装系统依赖，无需执行 `playwright install firefox`。

### Camoucat 启动失败排查

如果日志包含：

```text
libgtk-3.so.0: cannot open shared object file
Couldn't load XPCOM
```

说明 Firefox 系统库没有安装完整。优先重新执行：

```bash
sudo ./.venv/bin/python -m playwright install-deps firefox
```

在 Debian 11/PVE 7 上，也可以先补最直接缺失的 GTK 3 库，再重新启动：

```bash
sudo apt-get update
sudo apt-get install -y libgtk-3-0
ldconfig -p | grep libgtk-3
./.venv/bin/python main.py
```

如果 `apt-get update` 提示某个 Bullseye `Release file ... is expired`，先检查并修复已经失效的软件源，不要跳过签名或关闭安全校验：

```bash
grep -RniE 'bullseye|debian-security' \
  /etc/apt/sources.list \
  /etc/apt/sources.list.d/
```

如果命令行显示已经激活 `.venv`，可通过以下命令确认实际解释器以及 Camoucat 的加载位置。pyenv 创建的虚拟环境仍可能从 pyenv 目录加载 Python 标准库。

```bash
./.venv/bin/python -c 'import sys; print(sys.executable)'
./.venv/bin/python -c 'import camoucat; print(camoucat.__file__)'
```

我想去西門町，和大家一起喝珍珠奶茶。
