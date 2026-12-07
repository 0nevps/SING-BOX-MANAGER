# Sing-Box Manager

面向 Linux VPS 的 `sing-box` 服务端交互式终端管理工具。基于 Bash 安装器与 Python 3 标准库构建，无需 pip 依赖、虚拟环境或手写 JSON 配置，即可通过终端菜单管理节点、多用户权限、分节点代理出口、端口转发、ACME 证书与系统服务。

> 支持系统：Debian 11 / 12 / 13、Ubuntu 22.04 / 24.04（`systemd`，`x86_64` / `ARM64`） · 内核引擎：`sing-box 1.14.x`（`with_acme`）

---

## 快速安装

在支持的 Linux VPS 上执行（直接从本仓库 `main` 分支解析当前提交并校验源码包，不依赖项目 Tag 或 Release）：

```bash
curl -fsSL https://raw.githubusercontent.com/0nevps/SING-BOX-MANAGER/main/install.sh | sudo bash -s -- 0nevps/SING-BOX-MANAGER
```

> 安装脚本会安装系统依赖、创建 `systemd` 服务并写入 `/opt/sbmanager` 等目录。执行前请先审阅 [install.sh](install.sh) 与 [安装与升级](docs/INSTALLATION.md)。

安装完成后，交互终端会自动打开主菜单；无交互终端时可随时运行 `sudo sbmanager`（root 终端可直接运行 `sbmanager`）。

---

## 终端界面预览

```text
╭──────────────────────────────────────────────────────╮
│              SING-BOX MANAGER · 主菜单               │
╰──────────────────────────────────────────────────────╯

  主机名        vps-jp-01
  系统          6.1.0-amd64
  发行版        Debian GNU/Linux 12

  BBR           ● 已开启
  sing-box 服务 ● 运行中

────────────────────────────────────────────────────────

  ── 业务配置 ──
   1) 节点管理
   2) 用户管理
   3) 出口管理
   4) 端口转发

  ── 运行与维护 ──
   5) 服务管理
   6) 备份与恢复

  ── 系统设置 ──
   7) 网络设置
   8) 更新与卸载

   0) 退出
```

界面采用圆角标题框、青色编号与语义状态圆点（`●` / `○`），支持窄终端自动折行；通过重定向、`TERM=dumb` 或 `NO_COLOR=1` 可输出纯文本。

---

## 支持的协议与功能

### 入站节点

| 协议 | 默认端口 | 证书要求 | 说明 |
| --- | --- | --- | --- |
| **VLESS + REALITY + Vision** | TCP 443 | 无需自有证书 | 支持按入口 IPv4 推荐附近握手目标，保存前校验 TLS 1.3 与证书 |
| **Hysteria2** | UDP 443 | ACME 域名证书 | 支持 UDP 端口跳跃（`nftables` 独立表），证书域名须填写域名 |
| **VLESS + WebSocket + TLS** | TCP 8443 | ACME 域名证书 | 支持直连 VPS 或经 Cloudflare 443 回源，自动生成随机 WS 路径 |
| **AnyTLS** | TCP 443 | ACME 域名证书 | 独立用户密码，支持 `anytls://` 分享链接与 sing-box 配置导出 |
| **Snell v5** | TCP 443 | 无需证书 | 单用户独占端口（客户端用 v4），直接输出 Loon / Egern / Shadowrocket 配置 |

### 核心能力

* **多用户与细粒度隔离**：按名称和编号管理用户，同一用户在不同节点使用独立连接密钥（UUID / 密码 / PSK），支持单独启用、停用、取消权限与重置密钥。
* **分节点代理出口**：支持通过 `http://`、`socks5://`、`ss://`（AEAD 与 Shadowsocks 2022）分享链接导入出口；同一用户在不同节点可分别绑定不同出口或直连（`DIRECT`）。不支持 UDP 的出口会显式阻止 UDP，不回退到 VPS 直连。
* **独立端口转发**：基于 `sing-box` 原生 `direct` 入站，支持 TCP、UDP 或 TCP + UDP 直连转发，无需创建用户或证书。
* **网络与性能设置**：支持“节点直连流量仅用 IPv4”（不修改系统全局 IPv6、不影响代理出口和独立端口转发）以及一键启用当前内核的 BBR（`fq` + `bbr`）。
* **ACME 证书托管**：由 `sing-box` 自动通过 HTTP-01 申请和续期 Let's Encrypt 证书，内置 DNS 解析与本地证书检查。
* **事务化部署与回滚**：写配置前自动校验、预检端口占用、加锁并创建可读时间戳备份；应用或服务检查失败时自动回滚数据、配置与服务状态。

> **设计边界**：本工具专注单机终端管理，不包含 Web 面板、多 VPS 集中管理、流量计费、自动出口切换或 Cloudflare API 自动配置。

---

## 第一次使用

1. **添加节点**：进入 `1 节点管理 → 2 添加节点`，按提示选择协议并填写地址、端口与证书域名（无需手动设置全部协议）。
2. **创建用户并开通权限**：进入 `2 用户管理 → 2 添加用户`，再通过 `5 开通节点` 授权（也可用 `3 添加用户并开通全部节点` 一步完成）。
3. **（可选）绑定出口**：通过 `3 出口管理 → 2 添加出口` 导入分享链接，再用 `5 切换用户出口` 绑定到指定用户的节点。
4. **启动服务**：首次配置完成后进入 `5 服务管理 → 2 检查配置并启动服务`。首次启动成功后，后续修改会自动校验并更新服务。
5. **获取连接信息并实测**：进入 `1 节点管理 → 1 查看节点` 复制分享链接或客户端配置，并结合 `5 服务管理 → 3 查看日志 / 4 检查证书` 使用客户端实际测试连通性。

> 保存设置或服务检查通过均**不代表客户端已可连通**；实际连接仍取决于域名解析、云安全组/防火墙及网络环境。

---

## 系统与网络要求

* **操作系统**：Debian 11 / 12 / 13 或 Ubuntu 22.04 / 24.04，带 `systemd`，需 `root` 权限运行。
  * Debian 11 自带 Python 3.9 已通过自动化测试；在真实 Debian 11 主机上的安装、服务运行、回滚与客户端连通性尚未完成实测。
* **软件依赖**：安装器自动准备 `python3`、`curl`、`ca-certificates`、`tar`、`iproute2`、`util-linux`、`procps`、`kmod`、`nftables`；Python 业务代码仅使用标准库。
* **sing-box 版本**：支持 `1.14.x` 且必须包含 `with_acme`；安装器从 SagerNet 官方 Release 下载并校验官方 SHA-256 摘要，默认安装 `1.14.4`（若用户已升级到更新的 `1.14.x`，更新管理程序时会予以保留）。
* **证书与端口**：使用 ACME HTTP-01 申请证书时，证书域名须正确解析到 VPS，且公网 TCP 80 需可达源站（不支持 DNS-01）。Cloudflare 的 DNS 解析、橙云代理与 Origin Rules 需自行配置。

---

## 更新、升级与卸载

* **更新管理程序**：在菜单选择 `8 更新与卸载 → 1 更新管理程序`，或重新运行安装命令。每次都会从 `main` 拉取最新提交安装到 `/opt/sbmanager/builds/` 新目录并原子切换 `/opt/sbmanager/current`，保留全部数据与配置，并在成功后自动清理多余旧构建与安装备份。
* **升级 sing-box**：选择 `8 更新与卸载 → 2 升级 sing-box`，输入目标 `1.14.x` 稳定版本号，自动校验官方 SHA-256、测试配置并支持启动失败回滚。
* **彻底卸载**：选择 `8 更新与卸载 → 3 卸载全部`，确认删除路径后停止服务、清理托管的 `nftables` 端口跳跃规则并移除全部程序、配置、数据与 `sbmanager` 命令。

---

## 安全与数据保护

* 数据目录与配置目录权限为 `0700`，状态、备份、恢复日志与凭据文件权限为 `0600`。
* 管理数据、备份与导出结果包含明文密码与连接密钥，请妥善保管；**切勿**在 Issue、日志截图或 Git 提交中公开完整分享链接、私钥或密码。
* 若配置应用与自动恢复均失败，系统会保留 `transaction.json` 恢复记录并阻止继续写入；请先通过服务日志排查，不要手动删除恢复记录。

---

## 项目结构与开发测试

```text
install.sh       Bash 安装与更新脚本
main.py          Python CLI 启动入口
sbmanager/       核心模块（core/、egress/、modules/、system/、cli.py）
tests/           基于 unittest 的自动化测试
docs/            安装升级与详细使用指南
```

在 macOS / Linux 开发环境运行测试（无需 root 或第三方包）：

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
bash -n install.sh
```

> `python3 main.py` 与安装后的 `sbmanager` 一样要求 Linux + root，并直接操作真实 `/var/lib/sbmanager/`、`/etc/sbmanager/config.json` 与 `systemd` 服务。实际安装、服务启停、证书签发与客户端连通性请在可丢弃的 Debian / Ubuntu 测试环境中验证。

---

## 相关文档

* [安装与升级指南](docs/INSTALLATION.md)：安装路径、升级回滚机制与卸载范围说明
* [详细使用指南](docs/USER_GUIDE.md)：各子菜单操作、Cloudflare 回源规则、端口跳跃、Snell / AnyTLS / IPv4-only / BBR 配置细节
* [贡献指南](AGENTS.md)：仓库结构、编码风格、测试与分发规范
