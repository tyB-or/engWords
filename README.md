<div align="center">

<img src="docs/logo.png" width="112" alt="词根拼词的图标">

# 词根拼词

**把单词拆开记：先懂它怎么来的，再写对、用对。**

用前缀、词根、后缀背英语单词，词汇量按雅思 7.5 准备。<br>
程序在你自己的电脑上运行，不用注册，学习记录只存在本机。

[![最新版本](https://img.shields.io/github/v/release/tyB-or/engWords?label=%E7%89%88%E6%9C%AC&color=1f5fd6)](https://github.com/tyB-or/engWords/releases/latest)
[![测试](https://img.shields.io/github/actions/workflow/status/tyB-or/engWords/build.yml?branch=main&label=%E6%B5%8B%E8%AF%95)](https://github.com/tyB-or/engWords/actions/workflows/build.yml)
![Python 3.9 或更新版本](https://img.shields.io/badge/Python-3.9%2B-c2410c)
[![许可证 GPL-3.0](https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF%E8%AF%81-GPL--3.0-0a7f58)](LICENSE)

[下载 Mac 应用](https://github.com/tyB-or/engWords/releases/latest) · [开始使用](#开始使用) · [怎么学](#怎么学) · [版本说明](#版本说明)

<br>

<img src="docs/card.webp" width="900" alt="单词卡片：contract 拆成 con 和 tract，每个意思用连线标出怎么引申来的">

</div>

## 为什么这样背

一个单词常有好几个意思，分开死记很容易混。拆开看，它们往往是从同一个画面来的。

以 **contract** 为例，`con-` 是“一起”，`tract` 是“拉”：

| 意思 | 怎么来的 | 放在搭配里记 |
| --- | --- | --- |
| *n.* 合同，契约 | 把双方“拉到一起”的约定 | sign a **contract**　签合同 |
| *v.* 收缩，缩小 | 向一起拉，于是变小 | **contract** sharply　急剧收缩 |
| *v.* 感染（疾病） | 病菌被“拉到一起”、拉到自己身上 | **contract** a disease　染上疾病 |

认识 `tract` 以后，attract、extract、abstract 也就有了线索。

懂了来历还不够，所以每个词都要真的写出来，词性和意思也放在搭配里考。这个程序只重点练三样：**拼写、词性、意思**。

## 特点

| 特点 | 说明 |
| --- | --- |
| **看得见的拆分** | 用连线标出每个意思来自哪个部件。换一个部件，就能看到还能拼成什么词 |
| **意思配搭配** | 每个意思有搭配、近义词和反义词，另有派生词、词族和词源 |
| **按记忆安排复习** | 用 FSRS-6 算法。拼写和每个意思分开算，忘了哪个就多练哪个 |
| **哪里弱练哪里** | 听写、默写、辨义常错的词可以分开练，数量自己定 |
| **随手能查** | 英文、中文都能搜。单词库里点一下，右边直接看意思，不离开列表 |
| **手机上也能刷** | 同一 Wi-Fi 下用手机刷单词，全程点按，不用打字 |

**词库**：11,697 个词，约 15,000 个意思，约 46,000 条搭配。其中 8,086 个词有拆分，其余拆不开的标为“整词”，一起学、一起查。

<table>
  <tr>
    <td width="50%"><img src="docs/start.webp" alt="学习的开始页：左边 8 种练法，右边是今天的新词、复习和各环节进度"></td>
    <td width="50%"><img src="docs/study.webp" alt="辨义：看搭配想词性和意思，按空格逐个显示答案"></td>
  </tr>
  <tr>
    <td align="center"><b>选练法</b>：今天学多少、做到哪，一眼看清</td>
    <td align="center"><b>辨义</b>：看搭配，想词性和意思</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/table.webp" alt="单词库：按前缀列出意思、掌握情况和涉及的单词"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><b>单词库</b>：按前缀、词根、后缀看掌握了多少</td>
  </tr>
</table>

## 开始使用

### Mac 应用

适用于 M 系列芯片、macOS 13 或更新版本，不需要安装 Python。

1. 到[发布页](https://github.com/tyB-or/engWords/releases/latest)下载 `.dmg` 文件。
2. 打开后，把“词根拼词”拖进“应用程序”。
3. 第一次打开会被系统拦住，因为应用没有经过 Apple 公证。到“系统设置 → 隐私与安全性”里点“仍要打开”。

### 用源码运行

Windows、Intel 芯片的 Mac 用这种方式。需要 **Python 3.9 或更新版本**，不用装别的依赖。

```bash
git clone https://github.com/tyB-or/engWords.git
```

```bash
cd engWords
```

```bash
python3 server.py --open
```

浏览器会自动打开，地址一般是 `http://127.0.0.1:8765`；端口被占用时会换一个，以终端里显示的为准。在终端按 `Ctrl+C` 停止。

也可以双击启动：

- **Mac**：双击 `启动.command`。如果下载的是 ZIP，系统可能会拦住这个文件，改用上面的命令即可。
- **Windows**：双击 `启动.bat`。安装 Python 时要勾选 **Add python.exe to PATH**。用命令启动时，把 `python3` 换成 `py`。

> [!NOTE]
> 播放还没存到本地的发音需要联网，其他功能可以离线使用。Windows 已通过自动测试，还没有在真机上长期用过；Linux 没有测试。

<details>
<summary><b>自己打包 Mac 应用</b></summary>

<br>

在 M 系列芯片的 Mac 上运行，需要 Xcode 命令行工具，结果在 `dist/`：

```bash
python3 -m pip install pyinstaller && zsh packaging/build-mac.sh
```

打包出来的应用支持的最低系统版本，取决于所用的 Python。用 Homebrew 的 Python 打包，旧版 macOS 可能打不开；可以用 `PYTHON=/路径/python3` 换一个。

</details>

## 怎么学

每天先学新词，再复习。默认每天 50 个新词，最多复习 50 个单词，都可以在设置里改。

**新词**：新学 → 听写 → 默写 → 辨义

| 环节 | 做什么 |
| --- | --- |
| **新学** | 每 7 个词一组，先照着写，再回想着写 |
| **听写** | 听发音，写出单词 |
| **默写** | 看意思和搭配，写出单词 |
| **辨义** | 看搭配，想词性和意思，再看答案 |

每个环节结束时，会把写错的词再练一遍。

**复习**：第 1 轮辨义，只考到期的意思；之后每轮先默写、再辨义，只做没过的词，直到没有错的。

### 学习模式

打开“学习”，左边选练什么，右边看数量和进度。学到一半离开，下次点“继续学习”会接着做。

| 分类 | 模式 | 练什么 |
| --- | --- | --- |
| **今天的任务** | 智能学习 | 先学新词，再复习 |
| | 只学新词、只复习 | 只做其中一样 |
| **薄弱专练** | 听写常错、默写常错、辨义常错 | 近期在这一步答错的词，算进复习安排 |
| **随时练** | 今日速刷 | 快速过一遍今天的词 |
| | 随机抽查 | 从学过的词里抽，可选听写、默写或辨义 |

“随时练”不改动复习时间。薄弱专练和随时练的数量都可以调，会各自记住。

### 常用快捷键

快捷键都标在按钮旁边。学习时常用的有：

| 按键 | 作用 |
| --- | --- |
| **空格** | 看答案或提交，再按一次到下一个 |
| **回车** | 收藏 |
| **1、2、3** | 记得、不记得（想不起来）、已掌握 |
| **按住 Esc** | 看提示，松开恢复 |
| **退格** | 显示“写错了”以后按，表示是手误，按写对算 |
| **Tab** | 跳过，稍后再做 |
| **Ctrl+P** | 播放发音 |

在单词库和单词情况里点开单词后，**J、K** 看上一个和下一个，**S** 收藏，**M** 标为已掌握，**回车** 打开完整卡片，**Esc** 关闭。误点已掌握，5 秒内可以撤销。

## 手机访问

默认关闭。在电脑的“设置 → 手机访问”里设好密码后打开，再用手机浏览器打开那里显示的网址。Windows 第一次会问是否允许联网，请勾选“专用网络”并允许。

> [!WARNING]
> 手机和电脑之间没有加密（HTTP）。请只在自己信任的 Wi-Fi 下使用，不要把端口开放到公网。

<p align="center">
  <img src="docs/phone-home.webp" width="260" alt="手机刷单词：选择到期复习、新词预习、错词等范围">
  <img src="docs/phone-word.webp" width="260" alt="手机上看单词：拆分、意思、搭配和近义词">
</p>

## 数据和备份

- 学习记录在 `data/`，自动备份在 `backup/`，默认每天一次。这两个文件夹都不会上传到 GitHub。
- 打包成应用后，记录存在 `~/Library/Application Support/engWords/`，和用源码运行时的记录互不相通。
- 换电脑时，先停止程序，再把 `data/` 复制过去。
- 更新程序或词库，不影响学习记录。

## 版本说明

### 1.0.0（2026-12-27）

**解决的问题**

| 原来的问题 | 现在 |
| --- | --- |
| 辨义用回车看答案、用 S 收藏，和其他环节不一样，容易按错 | 学习中统一：空格看答案或到下一个，回车收藏 |
| 单词有几个意思时，从第二个起，没看答案就不能选“想不起来”，按 2 改到的是上一个意思 | 一次只考一个意思，按键只管高亮的那个，每个都能直接选“想不起来” |
| 复习的步骤多，没记住的词要辨义、听写、默写，还要跟写和拼写 | 分轮进行：第 1 轮辨义，之后每轮先默写、再辨义，只做没过的词，直到没有错的 |
| 听写或默写时标为已掌握，做完后又多出一小轮新词 | 只有新学时标的会补上，之后标的不再补新词，当天照样算完成 |
| 只有 4 种练法，不能专门练常错的地方 | 学习模式增加到 8 种，听写、默写、辨义常错的词可以分开练，数量自己定 |
| 在单词库里看一个词，要离开列表 | 点单词，在右边直接看发音、拆分、意思和搭配 |
| Mac 上运行时要开着终端窗口，Windows 上没有启动文件 | 可以打包成 Mac 应用（M 系列芯片），Windows 可以双击 `启动.bat` |

另外重新设计了界面，更新了截图。

**从旧版更新**：学习记录不受影响；做到一半的复习可以接着做，考过的不用重考。

<details>
<summary><b>更早的修改</b></summary>

- 词库新增的意思还没考过时，“单词情况”会打不开，已修复。
- “继续学习”的回车快捷键只在部分页面有效，现在除学习页和筛词页外都能用，并标在按钮上。

</details>

## 内容的准确性

一部分拆分，以及引申、搭配和词源，由 AI 编写。拆分和释义对照过公开资料，词源对照过 Wiktionary，但仍可能有错，请以正规词典为准。

## 参与开发

发现拆分、释义有错，或者有别的建议，欢迎提 [Issue](https://github.com/tyB-or/engWords/issues)。后端只用 Python 标准库，网页没有使用框架。

<details>
<summary><b>文件说明</b></summary>

```text
├─ server.py       程序入口
├─ 启动.command    Mac 上双击启动
├─ 启动.bat        Windows 上双击启动
├─ packaging/      打包成 Mac 应用
├─ app/            排期、统计、词库导入、发音、备份
├─ web/            网页，没有使用框架
├─ words/          词库（JSON）
├─ docs/           README 里的截图
└─ tests/          测试
```

</details>

运行测试：

```bash
python3 -m unittest tests.test_app tests.test_phone
```

## 数据来源和致谢

| 来源 | 用在哪里 | 授权 |
| --- | --- | --- |
| [BAWF](https://cgg-projects.github.io/BAWF_V1/) | 单词拆分，做过修改 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| [ECDICT](https://github.com/skywind3000/ECDICT) | 部件的意思、中文释义、音标 | MIT |
| [engra](https://github.com/eslsoft/engra) | 词表、核对拆分 | MIT |
| [WordNet](https://wordnet.princeton.edu/) | 核对释义 | WordNet License |
| [Wiktionary](https://www.wiktionary.org/) | 核对词源和近反义词 | CC BY-SA |
| [TypeWords](https://github.com/zyronon/TypeWords) | 6 个音效；学习流程参考了它的做法 | GPL-3.0 |
| [py-fsrs](https://github.com/open-spaced-repetition/py-fsrs) | 复习安排的公式和默认参数 | MIT |

发音来自有道词典的网页地址，不是正式的开发接口，以后可能失效。本仓库不包含发音文件，播放过的只缓存在你的电脑上，请仅供个人学习使用。

本项目与以上各项目、有道和雅思官方都没有关联。

## 许可证

本项目按 [GPL-3.0](LICENSE) 发布：可以自由使用、修改和分发，但分发修改后的版本时，也要按 GPL-3.0 公开源代码。

第三方的数据和音效仍按各自的授权使用，详见 [第三方授权.md](第三方授权.md)。
