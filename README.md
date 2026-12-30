# 米家岛仔插件 · Windows 本机桥接

为米家岛仔插件 isle.mijia 1.4.3 提供本机数据源。第三方个人项目，适用于 Windows x64 和米家中国大陆服务。请先试用演示模式。

## 启动

安装带 Tcl/Tk 的 Python 3.12。下载本仓库源码并解压，在仓库根目录打开 PowerShell，运行以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bridge\main.py
```

以后只需执行最后一行。点击「体验演示」使用模拟设备，或选择「扫码登录」并在米家 App 确认。打开岛仔插件集市安装「米家岛仔插件」，审核上架前可用开发者工具安装投稿目录的 plugin.json。源码版请从岛仔进入安装页面。

点击「复制配对码」，在「米家岛仔插件」的「授权数据源」中核对读取地址 http://127.0.0.1:39861/status 和写入地址 http://127.0.0.1:39861/control，粘贴配对凭据后保存。不要分享配对码或将其发往其它地址。每台电脑只运行一个实例。

## 系统托盘

点击窗口右上角的关闭、最小化或「隐藏到托盘」，桥接会继续同步设备并提供本机服务。单击通知区域的米家图标可恢复窗口，图标也可能位于隐藏图标菜单中。右键可选择显示窗口或退出桥接。窗口中的「停止服务」也会退出程序。如果托盘不可用，窗口会保留在任务栏中。

使用 `--minimized` 参数可以直接启动到托盘。打包版可勾选「登录 Windows 时启动」。从旧版源码升级时请重新安装 requirements.txt 中的依赖。

### 可选的 EXE 打包步骤

在仓库根目录安装上述依赖后，可使用同一虚拟环境打包。生成的 EXE 只包含桥接程序，插件仍由岛仔单独安装。

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --onefile --windowed --name MijiaBridge --icon bridge/icon.png --add-data "bridge/icon.png;." --hidden-import pystray._win32 --collect-all mijiaAPI bridge/main.py
.\dist\MijiaBridge.exe --minimized
```

## 数据与风险

演示只修改模拟设备。真实账号下，普通灯具可直接切换。暖气、摄像头、插座和未知用途的设备需要确认，桥接会再次检查确认参数。执行场景可能同时操作多台家电。

请同时更新插件和桥接。收到 HTTP 202 仅表示请求进入队列。可读属性还需核对设备回读结果，场景和只写指令只报告受理情况。快照不完整时，插件标注部分数据并暂停异常提醒。用电和费用按运行期间采样估算。第三方接口可能发生变化。

桥接程序通过 mijiaAPI 5.0.0 访问小米账号及米家云端，通过 miot-spec.org 获取设备规格。仅监听本机回环，向获授权的插件提供家庭、房间、设备状态和属性、场景、用电估算及控制回执。登录会话、配对码及用电记录通过当前 Windows 用户的 DPAPI 保护，存放于 %LOCALAPPDATA%\IsleMijia\session.dat。请勿上传该目录。停止使用时可在岛仔撤销授权，在桥接窗口清除本机授权并停止服务。云端会话需在小米账号中自行管理。

源码和图标按 GPL-3.0-or-later 提供，见 LICENSE。依赖各自遵循其许可证。

## 演示回归

在仓库根目录运行下面的命令。Python 测试使用虚构快照和仅监听本机随机端口的演示桥接。Node.js 测试读取插件源码，请将最后一个参数替换为本机的 main.js 路径。两组测试均无需登录米家。

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node tests/plugin-regression.js ../mijia-pr/plugins/isle.mijia/main.js
```

也可点击「体验演示」，在岛仔的设备列表中切换客厅主灯。点击暖气控制器或未知设备时，应先显示设备名称、操作和目标值。取消后读数保持不变。确认提交后，在收到回执和对应的新读数前，常驻岛显示「等待确认」。测试脚本另行模拟延迟、失败及大户型截断。
