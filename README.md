# 显卡账号平台

把一台多卡 Linux 服务器拆成“每人可见的卡 + 可提交期限”。网页外观和管理流程与现用的 Mars Console 一致：管理员登录后建账号、勾选显卡、设置到期时间；普通用户只能看到自己的卡，也只能在 `ht-smi` / `nvidia-smi` 里看到自己的进程。

这个仓库是可复刻的方案，不含现网账号、密码和使用记录。换一台机器时改配置再安装，然后在网页里重新分卡。

## 能做什么

- 按卡号把机器拆开。一个人可以只有 0 号卡，另一个人可以是 `4,6`。
- 同一张卡可以分给多个人。这是可见范围和使用资格，不是把卡从机器上物理拆走。
- 给账号设一个到期时间。到期后不能再提交新任务，已经跑着的任务不杀，登录也不锁。
- 新账号的家目录落在配置的数据盘上，目录权限 `750`，别人进不去。
- 管理员在网页上新增、修改、删除账号，也可以临时进入某个账号的视角。

一个账号只有一个到期时间。额外加一张卡时，这张卡和原来的卡共用这个时间。

## 目录

| 路径 | 作用 |
|---|---|
| `console/` | 网页和接口。界面在 `console/static/index.html` |
| `sbin/gpu-console-ctl` | 唯一的 root 助手：建账号、改卡、改期限、校验密码 |
| `sbin/ht-smi-wrap` | 限制能查询的卡号，并隐藏别人的进程 |
| `sbin/htgpu-policy-enforce.sh` | 每小时检查，到期则移出 `video` 组 |
| `profile.d/htgpu-policy.sh` | 登录时写入可见卡环境变量 |
| `deploy/install.sh` | 安装到目标机器 |
| `docs/平台说明.md` | 给老师看的说明 |

## 换机器部署

目标机器需要 systemd、Python 3 和 `sudo`。显卡查询命令可以是 Mars 的 `ht-smi`，也可以换成 `nvidia-smi`。

```bash
sudo bash deploy/install.sh
```

第一次运行只生成 `/etc/htgpu-platform.conf`。按那台机器改完再运行一次：

- `HOME_ROOT`：新用户家目录放在哪块盘
- `CONSOLE_USER`：跑网页的已有 Linux 账号
- `SMI_REAL`：真正的显卡查询程序。Mars 上是 `/opt/htdriver/bin/ht-smi.real`
- `SEED_ADMINS`：第一批管理员
- `GPU_COUNT`：网页里可勾选的卡数量

安装完成后用管理员的 Linux 密码打开 `http://<机器地址>/`。业务账号不会自动带过去，在网页里重新建。

不要把这个安装直接盖到已经在用的机器上，除非配置和现网一致。安装会替换 `ht-smi` 包装和网页服务。

## 分卡时实际写到哪里

每个用户一个文件：`/etc/htgpu-policy/users/<用户名>`

```
user=mxm
gpus=4,6
until='2027-01-14 23:59:59'
holder=''
note=''
```

同时会发生三件事：

1. 在 `video` 组里，并且没过期，才能打开显卡设备、提交新任务。
2. 登录环境变量 `HC_VISIBLE_DEVICES` 和 `HPCC_VISIBLE_DEVICES` 设成上面的卡号。
3. `ht-smi` / `nvidia-smi` 只查询这些卡，进程表里只留下这个用户自己的 PID。

管理员名单在 `/etc/htgpu-policy/admins`。管理员不受卡号和进程过滤限制。

## 安全边界

- 仓库和配置文件里不放密码。网页给新用户生成的密码只记在 root 可读的 `/etc/htgpu-policy/secrets/`。
- 网页进程只能免密执行 `/usr/local/sbin/gpu-console-ctl`，不能免密做其他 root 操作。
- 过滤的是显卡查询命令，不是整个系统。知道 PID 时，`ps` 仍可能看到别人的命令行。
- 数据盘没有按用户做配额。家目录互不可进，但磁盘满了会影响所有人。
