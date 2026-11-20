# 服务器上的采集浏览器（2026-11-16试运行，2026-11-20已放弃）

> 已停用：本人扫码登录后，商品页始终被判成需要验证；同一时间Mac上弹出的滑块本人拖过后就能采。用户决定不再用服务器，改用家里常开的Windows电脑。四个服务已停用并取消开机自启，下面只作记录。要彻底清理可再删`/etc/systemd/system/tmall-{xvfb,desktop,vnc,chrome}.service`、`/home/tmallbrowser`、`google-chrome-stable`和`/swapfile`。

在服务器上跑一个正常桌面版Chrome，本人扫码登录淘宝，装上和Mac同一套采集扩展。不用Playwright之类的程序控制，不隐藏、不伪装任何浏览器标记，不用代理。遇到登录页或验证照样停下这一轮发飞书，由本人处理。

试运行目的：看机房IP加正常Chrome能不能稳定采集。连续几天能采全就不用再占一台电脑；一弹验证就改用常开的Windows电脑。

## 组成

| 部分 | 说明 |
|---|---|
| 运行账号 | `tmallbrowser`，不能登录shell，浏览器资料、扩展都在`/home/tmallbrowser/`（700权限） |
| 虚拟显示器 | systemd服务`tmall-xvfb`，显示器`:1`，1600×1100 |
| 窗口管理 | `tmall-desktop`（openbox） |
| 远程桌面 | `tmall-vnc`，只监听服务器本机5901端口，外网连不上，要经SSH隧道；密码在`/root/.config/tmall-feasibility/vnc-password` |
| Chrome | `tmall-chrome`，Google官方源装的正式版，资料夹`/home/tmallbrowser/chrome-profile`，开机自启，退出后10秒自动重开 |
| 扩展 | `/home/tmallbrowser/extension`，配置`config.local.js`里`agent: 'server'`，上传到`http://127.0.0.1/monitor`，采集时段错开为北京时间0:45、12:15、20:45 |

服务器另加了2G交换空间（`/swapfile`），内存只有1.8G，Chrome开淘宝页比较吃内存。

## 第一次：连上远程桌面，扫码，装扩展

1. 在自己电脑的终端里开隧道，这个窗口保持开着：

   ```bash
   ssh -N -o ServerAliveInterval=30 -L 5901:localhost:5901 root@8.159.157.142
   ```

   不加`ServerAliveInterval`的话，隧道空闲一段时间会被服务器断开（2026-11-17遇到过），远程桌面随之掉线。

2. 另开一个终端窗口，看远程桌面密码（只在自己终端里看，不要贴进聊天）：

   ```bash
   ssh root@8.159.157.142 cat /root/.config/tmall-feasibility/vnc-password
   ```

3. Mac上在访达按Cmd+K，输入`vnc://localhost:5901`，连接后输入上一步的密码。Windows电脑用任意VNC客户端连`localhost:5901`。
4. 看到的就是服务器上的Chrome。点淘宝首页「立即登录」，用手机淘宝扫码。淘宝要短信或其他验证，由本人在这个窗口里完成。
5. 地址栏打开`chrome://extensions`，右上角打开「开发者模式」，点「加载已解压的扩展程序」，路径栏输入`/home/tmallbrowser/extension`后选择。
6. 点工具栏拼图图标，把「天猫竞品采集」固定出来，点开面板，点「试采1个商品」。
7. 断开远程桌面、关掉隧道窗口都没关系，Chrome在服务器上一直开着。

## 平时

- 不用管。三个时段自动采，结果在网页「采集记录」里，飞书消息开头会写「采集电脑：server」。
- 飞书说要登录或遇到验证：按上面1到3步连上去处理，再点面板里的「现在采一轮」补采。
- 改了扩展代码：把`extension/`同步到`/home/tmallbrowser/extension`（不要覆盖服务器上的`config.local.js`），再连上去在`chrome://extensions`点刷新。
- 停用：`systemctl disable --now tmall-chrome tmall-vnc tmall-desktop tmall-xvfb`。
