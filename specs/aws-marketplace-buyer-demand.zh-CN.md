# AWS Marketplace 开源镜像买家需求

> 英文原版：[aws-marketplace-buyer-demand.md](aws-marketplace-buyer-demand.md)

## 目的与状态

这是一份证据综述，不是一手调研。它汇集了能够解释"AWS 客户为什么从 AWS Marketplace 购买开源软件镜像（AMI），以及他们期望镜像解决什么问题"的公开数据。它是 listing 文案、定位和定价评审的输入，不是预测，也不能替代一手漏斗数据。

**没有任何公开报告单独刻画 AMI 或开源镜像的需求。** AWS 不公布品类级销售数据，下面引用的分析报告要么覆盖 Marketplace 采购整体，要么覆盖开源消费整体。请把每个数字都视为方向性参考，并注明其来源。在对外材料中使用某个数字前请重新核查；来源核查日期为 2026-11-28。

## 结论

买家付费购买的不是"开源"。他们付费购买的是四样东西：

1. **一条他们已经有预算的付款路径** —— 承诺消费（committed spend）、合并发票、标准合同。
2. **一条合规与安全基线** —— 加固镜像、已知的 CVE 状况、补丁节奏、审计证据。
3. **到达可用系统的时间** —— 一键部署或 CloudFormation 部署，不需要自己拼装技术栈、不需要调优。
4. **一个负责任的主体** —— LTS、支持响应、升级路径、当前版本。

"开源"和"免费"是价格锚，不是差异化：买家总能在别处以零许可成本拿到同样的软件。差异化在 2、3、4。

## 如何解读这些证据

| 层级 | 它回答的问题 | 来源 | 强度 | 主要局限 |
| --- | --- | --- | --- | --- |
| 1. 渠道 | 为什么通过 Marketplace 购买？ | Forrester TEI（AWS 委托，2025 年 5 月）、IDC 印度（2025 年 10 月）、Canalys | 对采购行为而言较强 | 由 AWS 委托；并非 AMI 专属 |
| 2. 产品 | 为什么为镜像付费而不是自己构建？ | AWS APN 自建与购买对比、Linux Foundation、OpenLogic/Perforce、CIS、Chainguard、Datadog | 中等；多个独立来源相互印证 | 属于开源与镜像安全的一般性研究，不是 Marketplace 购买数据 |
| 3. 摩擦 | 还缺什么？ | AWS Marketplace 政策与版本文档、BYOL 指引、listing 结构 | 较弱；由平台规则推断 | 没有买家调查直接测量这些点 |

## 第一层 —— 买家为什么使用 Marketplace

Forrester 的总体经济影响（TEI）研究（2025 年 5 月，由 AWS 委托）是目前公开数据中最详细的买家侧材料。它结合了 6 位决策者访谈和一项针对 SMB 与公共部门组织的 419 份问卷，并对一个 10,000 人的复合企业建模。

报告的结果：377% ROI、NPV 74.4 万美元、不到 6 个月回本、解决方案发现时间减少 70%、采购速度提升 60%、上市时间加快 30%，每个新 SaaS 部署平均节省 20 天（含安全检查）。

问卷中采用 Marketplace 的前三大原因是**采购更快（67%）、购买前时间更短（58%）和节省成本（52%）**。定性结论都围绕合同、发票和审批，而不是软件功能：标准合同、private offer、一张合并发票，以及能够消耗现有 AWS 承诺消费的采购。

有一条访谈与镜像直接相关：某 IT 服务公司的采购负责人说，他们所在组织会自动批准"像 Amazon Machine Images 这样的开发工具，因为走 AWS 意味着对我们风险更低"，而且购买后工具"已经在那里，已经装好了"。

市场规模背景：

- Canalys 预测，经超大规模云厂商 Marketplace 的企业软件销售额将在 **2028 年达到 850 亿美元**，2023 年为 160 亿美元。
- IDC（印度，2025 年 10 月）：**100%** 的受访公有云用户使用云 Marketplace，**80%** 计划在 2025 年增加 Marketplace 支出，**40%** 把 26%–50% 的云支出走 Marketplace；AWS 将该渠道定位为替代 6–9 个月的采购周期。

解读：渠道的职责是让一笔采购**可被批准、可被支付**。AMI 产品继承了这个职责，而不是创造它。

## 第二层 —— 为什么买镜像而不是自己构建

AWS 自己关于 CIS 加固镜像"自建还是购买"的分析，是对镜像价值主张最清晰的表述。购买意味着：操作系统补丁自动化、基准版本更新由发布方跟进、不需要维护加固脚本、不依赖当初写脚本的人。自建则意味着：逐操作系统适配、脚本开发、跨多个 AMI 测试、用 Inspector 或 CIS-CAT 验证，以及每当基准版本变化就要重复投入。

买家对生产环境开源的期望很高，而内部能力往往跟不上（Linux Foundation《State of Global Open Source》，2025 年，与 Canonical 合作）：

| 对生产环境开源的期望 | 受访者占比 |
| --- | --- |
| 支持方响应时间低于 12 小时 | 71% |
| 长期支持（LTS）保证 | 53% |
| 快速安全补丁 | 47% |
| 关键业务负载必须购买付费支持 | 54% |

只有 34% 的组织有明确的开源策略，Linux Foundation 的结论是：多数组织期望企业级表现，却在治理和安全实践上投入不足。

OpenLogic/Perforce 的 2025 开源支持调查指向同一方向：补丁是需求第一位的服务（超过 50% 的受访者选择），而只有 13% 能自行打补丁、19% 有 LTS 供应商。

风险一侧由 Datadog 的 AMI 安全研究记录：黄金镜像会把补丁级别和配置固化进每一个由它启动的实例；公开或社区镜像可能带有密钥或恶意内容；名称混淆攻击针对镜像发现过程。Datadog 的建议——可信发布方、白名单、例行扫描、定期重建——正是精选 Marketplace 镜像应当提供的控制。

listing 本身也提供了商业证据：CIS 以约每计算小时 0.02 美元销售加固镜像，Chainguard 的 listing 主打每日重建和接近零的 CVE。两者卖的都是维护，不是软件本身。

## 第三层 —— 买家仍然没有得到的东西

这一层由平台规则和 listing 结构推断，因为没有调查直接测量它。

- **版本新鲜度。** AWS 会限制或临时下架不再合规的版本，并在两年后归档未使用的 AMI/容器版本。把 AMI ID 固定在基础设施即代码里的买家，需要一条当前且可预期的版本线；一个陈旧的 listing 就是一次待发生的支持事故。
- **残余运维。** AMI 消除的是构建和配置工作，不是运维。买家仍然要打补丁、备份、扩缩容和监控。暗示"什么都不用管"的 listing 会带来退款和支持摩擦。
- **许可清晰度。** BYOL 与含许可模式会改变买家的合同对手方，以及这笔支出能否消耗承诺消费。AWS 专门维护 BYOL 指引甚至迁移路径，说明买家在这里出错的频率有多高。
- **可验证的宣称。** 买家目前无法从 listing 中核实补丁节奏或 SLA；"加固"和"安全"是形容词。能通过安全评审的证据——基准、扫描日期、补丁策略、响应目标——很少以结构化方式公开。

## 待完成的任务（Jobs to be done）

三层证据的综合。中间一列是买家真正的问题；右列把它映射到本仓库已经在渲染的字段。

| 任务 | 买家的问题 | 证据 | listing 必须在哪里回答 |
| --- | --- | --- | --- |
| 拿到预算批准 | "我能用已经承诺出去的钱买它吗？" | Forrester TEI；IDC；Deployed on AWS 与承诺消费规则 | 定价模式、private offer、计费文案 |
| 通过安全评审 | "它能通过我们的评审和审计吗？" | CIS/AWS 自建与购买对比；Datadog；Linux Foundation | `Highlights`、`LongDescription`、`AdditionalResources` |
| 到达可用系统 | "多久能用起来？" | Forrester 部署效率结论；AWS 一键部署定位 | `ProductTitle`、`ShortDescription` |
| 有人可找 | "出问题谁修、多快？" | Linux Foundation 71%/53%；OpenLogic | `SupportDescription`、SLA 行 |
| 信任版本 | "它是最新的吗？怎么升级？" | AWS 版本限制与归档规则；Datadog 版本漂移 | 版本展示、发布说明、镜像指南 |

## 需要了解的商业机制

- 自 **2025 年 5 月 1 日**起，AWS 展示 **"Deployed on AWS"** 徽章，只有部署在 AWS 上的产品才能继续计入包括承诺消费抵扣在内的额外客户权益。AMI 运行在买家自己的 AWS 账户内，正属于 AWS 所描述的"部署在 AWS 上"的情形；买家指南的表述是此类产品"通常符合条件"（typically qualify），且资格按产品逐一判定。
- private offer 和免费试用属于同一个采购故事：它们让买家在已批准的渠道内启动，而不是另走一套供应商准入流程。
- 第三方分析报告称，服务器类产品（AMI、容器、ML）的 AWS listing 费率为 20%，而 SaaS 为低个位数。该数字**尚未**与当前 AWS 费率表核实，任何定价决策前必须确认。如果属实，它可以解释为什么独立开源镜像很少能靠许可本身变现，以及为什么常见的做法是捆绑支持或订阅。

## 局限

- Forrester TEI、IDC 和 Canalys 的研究均由 **AWS 委托**；它们衡量的是 Marketplace 的价值，不是品类需求，且 ROI 数字是建模结果。
- 419 份问卷覆盖 SMB 与公共部门，不代表企业买家的整体。
- Linux Foundation 与 OpenLogic 的数据描述的是一般开源实践，不是通过 Marketplace 完成的采购。
- 没有任何来源区分付费与免费 AMI listing，也没有衡量按 listing 内容划分的转化。关于文案改动能带来什么效果的假设，在一手数据出现之前都未经验证。

## 什么会推翻这个结论

- AWS 公布 AMI/容器品类的收入或买家数量。
- 一手漏斗数据表明免费 listing 仅凭内容就能转化。
- 容器或 SaaS 交付取代 AMI，成为自管理形态的默认选择。
- 承诺消费对镜像的资格规则发生变化。

## 对本仓库的含义

- **产品新鲜度是需求侧工作，不是目录卫生。** 版本时效、补丁节奏和升级路径是买家用来论证购买、通过评审的证据。见 [`product-freshness-workflow.md`](product-freshness-workflow.md)。
- **listing 内容应明确承载这四类任务。** [`marketplace-product-content.md`](marketplace-product-content.md) 中渲染的字段已经为亮点、支持详情、学习资源和版本展示留了位置；缺的是这些宣称背后的证据（基准、扫描日期、补丁策略、响应目标）。
- **以维护和结果打头，而不是"开源"或"免费"。** 社区版是价格锚；支持、加固、当前版本和部署速度才是产品。
- **不要宣称没有证据的合规。** FedRAMP、STIG 和 CIS 的宣称必须带具名基准和验证日期，否则正好制造买家想避免的采购风险。

## 来源（核查于 2026-11-28）

- Forrester，《The Total Economic Impact of AWS Marketplace》（2025 年 5 月，AWS 委托）：<https://tei.forrester.com/go/aws/marketplace/>
- AWS，TEI 摘要：<https://aws.amazon.com/blogs/awsmarketplace/economic-impact-of-using-aws-marketplace-a-commissioned-study-by-forrester-consulting/>
- AWS APN，《How to Decide Between Building or Buying a CIS Hardened Image》：
  <https://aws.amazon.com/blogs/apn/how-to-decide-between-building-or-buying-a-cis-hardened-image/>
- Linux Foundation 与 Canonical，《The State of Global Open Source》（2025）：
  <https://canonical.com/blog/state-of-global-open-source-2025>
- OpenLogic/Perforce，《2025 State of Open Source Support》：
  <https://openlogic.com/system/files/2025-05/report-openlogic-2025-state-of-open-source-support.pdf>
- Datadog，《Amazon EC2 security: How misconfigured and public AMIs expand your cloud
  attack surface》：<https://www.datadoghq.com/blog/ec2-ami-risks/>
- IDC，《AWS Marketplace Launch in India》（2025 年 10 月，IDC #AP53841125）：
  <https://aws.amazon.com/resources/analyst-reports/idc/apac-ar-report-ardm-25-aws-marketplace-launch-in-india>
- Canalys，超大规模云厂商 Marketplace 预测：
  <https://www.canalys.com/newsroom/hyperscaler-cloud-marketplace>
- AWS，"Deployed on AWS" 徽章公告（2025 年 2 月）：
  <https://aws.amazon.com/blogs/awsmarketplace/aws-marketplace-announces-upcoming-expansion-to-saas-product-catalog/>
- AWS Marketplace 买家指南，承诺消费资格：
  <https://docs.aws.amazon.com/marketplace/latest/buyerguide/multi-product-solutions-buyer-faq.html>
- AWS Marketplace，单 AMI 版本限制：
  <https://docs.aws.amazon.com/marketplace/latest/userguide/single-ami-versions.html>
- AWS Marketplace，产品与 AMI 政策：
  <https://docs.aws.amazon.com/marketplace/latest/userguide/product-and-ami-policies.html>
- Coriol，《What we found looking at 300+ cloud marketplace listings》（2026），20% 服务器类费率的来源——未核实：
  <https://coriol.co/research/marketplace_research_2026.pdf>
