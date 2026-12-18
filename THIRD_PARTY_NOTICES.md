# 第三方依赖与发布说明

ZFlow 自有代码使用 [AGPL-3.0-only](LICENSE)。第三方软件、数据及商标保留原有权利。本次检查针对以源码、依赖清单及锁文件发布的仓库，不将依赖目录、编译产物或行情数据纳入发行包。

## 核查范围

按 [Python 运行依赖](requirements.txt)、[测试依赖](requirements-test.txt) 在 Python 3.12 下的本机安装元数据，以及 [npm 锁文件](frontend/package-lock.json) 中 120 个依赖条目核对。未发现阻止当前源码发布的明确许可冲突。不同平台、Python 3.10 的版本范围、日后更新及二进制分发需要按实际材料复核。

| 直接依赖 | 本次版本 | 许可 |
| --- | --- | --- |
| websockets、uvicorn、httpx（测试） | 15.0.1、0.58.0、0.29.0 | BSD-3-Clause |
| FastAPI | 0.168.3 | MIT |
| Next.js、React、React DOM | 16.5.3、19.3.1、19.3.1 | MIT |
| Lightweight Charts、TypeScript | 5.4.0、5.9.3 | Apache-2.0 |
| Tailwind CSS、@tailwindcss/postcss | 4.3.5 | MIT |
| @types/node、@types/react、@types/react-dom | 24.19.5、19.3.4、19.3.0 | MIT |

## 署名与分发边界

- [TradingView Lightweight Charts™](https://www.tradingview.com/) Copyright (c) 2026 TradingView, Inc. 年份按已安装 5.4.0 发行文件头。保留终端页面的署名和链接，升级时复核[上游 NOTICE](https://github.com/tradingview/lightweight-charts/blob/master/NOTICE) 和包内 LICENSE。
- 分发第三方代码或前端脚本时保留适用的版权、许可、免责声明及 NOTICE。Apache-2.0 还需标明对原文件的修改。其他宽松许可包括 ISC、0BSD、BlueOak-1.0.0 和 PSF-2.0。参见 [GNU 许可兼容说明](https://www.gnu.org/licenses/quick-guide-gplv3.html)。
- certifi 和 lightningcss 等采用 MPL-2.0。分发时保留适用文件的许可和源码获取说明，修改相关文件时遵守文件级公开要求。参见 [Mozilla FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/)。
- sharp 的部分平台包包含 LGPL-3.0-or-later 的 libvips，部分条目要求同时遵守 Apache-2.0 或 MIT。若分发容器或预编译文件，需核对实际链接方式、源码提供、替换或重新链接等[许可条件](https://www.gnu.org/licenses/lgpl-3.0.html)。
- caniuse-lite 的数据采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，分发相关数据时应保留[来源](https://github.com/browserslist/caniuse-lite)、署名、许可链接并说明修改。

该清单用于发布检查。若另行分发依赖或构建产物，应随包提供对应的完整许可和必要的源代码材料。
