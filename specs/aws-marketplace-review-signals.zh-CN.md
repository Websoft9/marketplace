# AWS Marketplace 开源镜像用户评论信号

> 配套证据：[aws-marketplace-buyer-demand.md](aws-marketplace-buyer-demand.md)
> 英文版：[aws-marketplace-review-signals.md](aws-marketplace-review-signals.md)

## 这是什么

这是一份小规模、结构化的**真实公开评论样本**，取自 AWS Marketplace 上的开源镜像（AMI）listing，用来检验配套文档中的需求假设。它不是问卷调查，也不代表全部买家。

采集日期：**2026-11-28**。方法：针对通过 22 个 Marketplace 搜索词（Websoft9、Bitnami、WordPress、Odoo、GitLab、Nextcloud、Moodle、Magento、Ubuntu、LAMP、Docker、Open edX、PostgreSQL、MongoDB、Redis、Kubernetes、pfSense、Jenkins、Grafana 以及各 Linux 发行版）找到的 140 个 AMI listing，逐个抓取其公开评论页（`/marketplace/reviews/reviews-list/<product-id>`）。其中 34 个 listing 至少有一条评论，共解析 **132 条已验证客户评论**。

132 条中，**70 条是长篇结构化评论**（"主要用途 / 最有价值 / 待改进"三段式），其中 60 条为 2026 年，特征与第三方（PeerSpot 类）同步评论一致；另外 **62 条是 2016–2024 年的简短自然评论**。两类评论行为不同，下文分开解读。

## 主要发现

1. **评分呈两极分布。** 自然评论为 5★ 32 条、4★ 9 条、3★ 4 条、2★ 5 条、1★ 12 条。镜像要么首次启动就能用，要么在用户接触到产品之前就失败，中间状态很少。
2. **前 30 分钟决定评分。** 几乎所有 1★ 自然评论都与登录、SSH、实例类型或"启动后始终不可用"有关，而不是功能。
3. **支持是决定性的，正反两个方向都是。** 买家会表扬能被叫出名字、响应及时的支持，也会惩罚"宣称了却没兑现"的 SLA。
4. **价格是否合理，是拿"别处免费"来衡量的。** 对开源组件收费却看不到附加价值，即使镜像能用，也会得到 1★。
5. **买家会主动问维护问题。** 一条 5★ 评论仍然在问镜像多久更新一次、已部署实例有没有补丁方法——这正是需求文档的核心论点。
6. **对操作系统镜像，买家关心 AWS 原生兼容性**（SSM、GuardDuty、Compliance-as-Code、支持的实例族），而不只是操作系统功能。

## 买家表扬什么

以下为摘录的中文译文，原文见文末链接；评论者昵称已省略：

- "已经完全配置并优化好了，实际在服务器上的工作量极小。" —— WordPress 镜像，5★
- "买它就是为了省去自己安装和更新的一切工作。他们更新镜像也很及时，你甚至不用在启动时跑 apt update。" —— Ubuntu 桌面镜像，5★
- "开箱即用，主要更新都已安装，安全设置也恰到好处。" —— Ubuntu 桌面镜像，5★
- "说明很完整，不只是 Magento 安装……支持也非常棒、非常及时。" —— Magento 栈，5★
- "立即可用——不需要任何手动安装或配置。" —— WireGuard 镜像，5★
- "运行很好，内核和软件包都是更新的。连接没有任何问题。这个镜像针对 AWS 做了优化。" —— Ubuntu 22.04，5★

反复出现的关键词是**时间、预配置、已更新、支持**。不是"开源"，也不是"免费"。

## 买家惩罚什么

**访问与首次登录**

- "无论 ARM 还是 x64，多次配置后都无法用 ubuntu 用户通过 22 端口 SSH 登录。我们已经确认安全组配置正确。" —— Ubuntu 22.04，2★
- "没有可用的用户。试了前 8 个字符，又试了前 8 位数字、跳过字符，都不行。" —— Ubuntu 桌面镜像，1★

**实例类型与区域支持**

- "这个 AMI 不支持大量用户使用的小规格实例……我们公司正在开会讨论，是否改用 Rocky、Alma 或 Amazon Linux。" —— Rocky Linux 8，2★
- "m6a 实例没有被标记为支持，这是个严重的疏漏。" —— Ubuntu 22.04，1★

**产品身份**

- "启动后不是 ERP 站点，而是一个 WordPress 站点……这是标错了。" —— ERPNext listing，1★（2024）

**意外收费与价格公平性**

- "还有一笔 495 美元的费用，5 天后到期。" —— Odoo listing，3★（2024）
- "OpenLiteSpeed 是开源且免费可得的版本……每月付 5 美元来用它很荒谬。" —— WordPress/LiteSpeed listing，1★
- "Tutor 今天扣了我 508 美元，而服务一秒钟都没能用，即使还在 30 天试用期内。" —— Open edX，1★

**陈旧与缺乏更新**

- "它已经非常过时了，缺乏支持和更新让它完全不可用……不兼容 AMD 实例或现代数据库实例。" —— WordPress 镜像，1★
- "这个多久更新一次？已部署的实例有补丁方法吗？" —— Snipe-IT，5★

**支持与文档**

- "宣称'7×24×365 支持'。我提了工单……48 小时后仍然没有回音。" —— Ubuntu 桌面镜像，4★
- "没有支持，也没有文档帮助排查。很难找到支持入口。" —— Snipe-IT，1★
- "说明糟透了。" —— Open edX，1★

**性能**

- "负载很轻服务器就挂了……SSH 连接时断时续。" —— WordPress/LiteSpeed listing，1★

## 买家明确提出的要求

这些要求出现在正面评论里，因此更像是可信的功能缺口，而不是情绪化抱怨：

| 要求 | 出现位置 |
| --- | --- |
| 已部署实例的补丁/更新方法与节奏 | Snipe-IT 5★ |
| 在 listing 中明确支持的实例族 | Rocky Linux 2★、Ubuntu 1★ |
| 数据位置与控制权（数据库在买家账户/RDS） | Odoo 3★ |
| 准确的 SLA | Ubuntu 桌面 4★ |
| 完整且与当前版本一致的安装说明 | Open edX 1★、Snipe-IT 1★ |
| AWS 原生工具兼容（SSM、GuardDuty、Compliance-as-Code、CIS/STIG） | Rocky Linux 3★ |

## 粗略的主题频次

132 条评论中的关键词命中数（一条评论可命中多个主题）。这只是粗略指标，不是编码后的分类体系。

| 主题 | 提及评论数 | 占比 |
| --- | --- | --- |
| 安装 / 配置 / 部署 | 77 | 58% |
| 网络 / SSL / DNS / 访问 | 70 | 53% |
| 稳定性 / 崩溃 / 性能 | 42 | 32% |
| 支持 | 41 | 31% |
| 登录 / 凭据 / SSH | 28 | 21% |
| 安全 / 加固 / 合规 | 27 | 20% |
| 更新 / 版本 / 补丁 | 26 | 20% |
| 价格 / 计费 / 许可 | 24 | 18% |
| 文档 / 说明 | 17 | 13% |
| 备份 / 监控 / 扩缩容 | 15 | 11% |

## Websoft9 的信号

检查的 **22 个 Websoft9 listing 中，只有 2 个有评论**，而且都是负面的：

- **Odoo on AWS**，3★（2024）：社区版，但"数据库在云端的某个地方，而不是你能控制数据的 RDS"，并且有一笔 "$495.00" 的费用 5 天后到期。
- **ERPNext on AWS**，1★（2024）：实例上跑的是 WordPress 而不是 ERPNext——"这是标错了"。

两个数据点在统计上说明不了什么。但它们说明：一旦出现评论，关注点是**准确性、数据控制权和费用透明度**，而不是功能深度。两个 listing 都应结合当前内容重新核对；评论来自 2024 年，描述的可能是更早的 offer。

## 映射到四类任务

| 任务 | 评论显示 | listing 动作 |
| --- | --- | --- |
| 付款路径 | 意外收费、续费/试用条款不清会产生 1★ | 写清包含什么、什么会续费、试用何时结束、有无第三方费用 |
| 安全基线 | 加固会被表扬；合规即代码与 AWS 工具兼容性被要求 | 写明基准、扫描日期、补丁策略；说明 SSM/GuardDuty/Inspector 支持情况 |
| 到达可用系统 | "开箱即用"是最常见的表扬 | 在 listing 中给出首次登录步骤、默认用户、密钥对、支持的实例类型 |
| 有人负责 | 支持质量决定 4★ 还是 5★、1★ 还是 2★ | 公布现实的 SLA、响应目标和升级路径；没有人力就不要宣称 7×24 |

## 局限

- 132 条是小样本且自选择；不满的买家更倾向于写评论。
- 样本偏向操作系统镜像和付费 listing；免费社区镜像很少积累评论。
- 132 条中有 70 条是 2026 年的同步式评论，读起来像被邀请撰写，主题与自然评论不同。
- 时间跨度为 2016–2026 年，部分抱怨可能描述的是后来已改变的产品。
- 评论衡量的是购买后的摩擦，不是需求；无法反映转化率或支付意愿。

## 来源（核查于 2026-11-28）

代表性评论页（均为公开页面）：

- Open edX：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-iji6gmbfbpi3o>
- WordPress powered by Amimoto：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-t2bj33h5corwa>
- Ubuntu Desktop 24.04 LTS：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-zbk3mpk2s6psk>
- Ubuntu 22.04 LTS：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-f2if34z3a4e3i>
- Rocky Linux 8：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-2otariyxb3mqu>
- Snipe-IT：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-ftyhmtw6fzyq6>
- Odoo on AWS（Websoft9）：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-wianvmztse7da>
- ERPNext on AWS（Websoft9）：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-rtwnv5bj57i5o>
- Magento 栈：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-renigxwgg5boq>
- LAMP CentOS 10 Hardened：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-54f35ofhhvrdm>
- PostgreSQL on Ubuntu Hardened：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-34vbk56swxjtm>
- AlmaLinux 8 Hardened：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-o565xdlcedcqu>
- CIS Hardened Image Amazon Linux 2023：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-fqqp6ebucarnm>
- WordPress with OpenLiteSpeed：<https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-welmqpneba3qa>
