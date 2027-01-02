"""Build and package the standard domain knowledge base template zip."""
import io
import json
import os
import zipfile
from pathlib import Path


AGENTS_MD = """# 领域知识库构建规范 (AGENTS.md)

本规范面向负责构建与维护领域知识库的 AI Agent。在根据用户提供的产品资料、操作手册、售后调研或行业文献提取并生成知识库文件时，必须严格遵守以下设计原则、安全红线与格式定义。

---

## 一、核心设计原则与安全红线（最高准则）

1. **去预设诱导（Anti-Priming，核心红线）**：
   - 知识库仅提供中立的背景常识、机型参数与术语表，**绝不能将未经受访者确认的假设作为既定事实注入对话**。
   - `hypotheses_NOT_RESPONDENT_FACTS.jsonl` 中所有条目必须严格设置 `"priming_allowed": false` 与 `"statistical_frequency_interpretation": false`。只有当受访者自发提及相关现象或痛点时，AI 访谈员才可中立追问。
2. **证据可溯源（Provenance & Traceability）**：
   - 所有的设备机型、概念术语、使用场景背景必须关联 `sources.jsonl` 中的来源 ID（如 `SRC-XXX`）。
3. **视觉素材默认隐藏（Visual Stimuli Hidden by Default）**：
   - `stimuli/manifest.jsonl` 中的所有多媒体辅助材料，其 `"interview_default"` 字段必须严格为 `"hidden"`，避免系统开场主动展示造成主观暗示。
4. **逐字保真与词表规范（Verbatim Fidelity）**：
   - ASR 热词表（`asr/hotwords.csv`）用于提升生僻词、专业术语的识别率；规范化映射（`asr/normalization_rules.json`）仅供内部检索对齐，严禁覆盖篡改受访者逐字原话。

---

## 二、目录结构与各文件字段规范

```
knowledge_base_template/
├── manifest.json                      # 知识库元信息声明（名称、领域、描述、主题别名、指引路径）
├── AGENTS.md                          # 知识库构建规范（Agent 执行参考）
├── README.md                          # 知识库使用与维护指南
├── knowledge/                         # 领域核心知识
│   ├── interview_guide.md             # 面向 AI 访谈员的访谈指引（机型分类、探索维度、去诱导红线）
│   ├── sources.jsonl                  # 来源文档、手册与文献
│   ├── models.jsonl                   # 具体型号规格与参数
│   ├── concepts.jsonl                 # 专业术语、零部件与实体定义
│   ├── families.jsonl                 # 产品形态/类别分类
│   ├── hypotheses_NOT_RESPONDENT_FACTS.jsonl # 待验证假设（带防注入声明）
│   └── usage.jsonl                    # 操作情景与术语背景
├── asr/                               # 语音识别辅助
│   ├── hotwords.txt                   # 纯文本热词（每行一词）
│   ├── hotwords.csv                   # 热词带权重与分类
│   ├── normalization_rules.json       # 错别字/口语化到标准词映射规则
│   └── phrase_hints_generic.json      # 通用引导短语
└── stimuli/                           # 视觉与多媒体刺激材料
    ├── manifest.jsonl                 # 刺激材料清单（默认 hidden）
    ├── photo_index.csv                # 图片资产索引
    └── photos/                        # 实物图片目录（存放 JPG/PNG/WebP）
        └── README.md                  # 图片放置说明
```

### 0. `manifest.json` 与 `knowledge/interview_guide.md`
- **`manifest.json`**：声明知识库核心元信息，平台上传预览时将优先确定性读取：
  - `schema_version`: 固定为 `1`
  - `kb_id`: 唯一短标识（如 `"lab-mixer-template"`）
  - `name`: 知识库显示名称
  - `domain`: 核心研究领域或设备类别
  - `description`: 50–150 字知识库简明描述
  - `language`: 默认 `"zh"`
  - `topic_aliases`: 建议关联的访谈主题名称列表
  - `interview_guide_file`: 访谈指引相对路径（默认 `"knowledge/interview_guide.md"`）
- **`knowledge/interview_guide.md`**：面向 AI 访谈员（01 Local Policy 与 04 Global Planner）的结构化中文访谈指引，建议包含：
  1. **机型/形态分类与关键背景维度**：明确列出本领域常见机型或产品类别（与 `families.jsonl` 对齐），提醒 AI 在自然对话中尽早了解受访者实际使用的形态、样本/使用场景及操作频率；
  2. **自然探索与中立追问建议**：给出开放式切入思路与贴近实操的追问方向；
  3. **去预设诱导红线**：显式强调不得预设痛点、不得把 `hypotheses_NOT_RESPONDENT_FACTS.jsonl` 中的假设当成既定事实发问。

### 1. `knowledge/sources.jsonl` (资料来源)
每行一个 JSON 对象，描述原始参考资料：
```json
{
  "id": "SRC-MANUAL-01",
  "type": "manufacturer_manual",
  "title": "XX型号操作手册",
  "publisher": "制造厂商",
  "date": "2026-01-01",
  "url": "https://example.com/manual.pdf",
  "notes": "厂商官方使用说明书",
  "trust": "manufacturer_primary"
}
```
- `type` 可选: `manufacturer_manual` (官方手册), `user_report` (用户调研), `standard` (行业标准), `catalog` (宣传册)。
- `trust` 可选: `manufacturer_primary` (厂商一手), `standard_primary` (标准一手), `secondary_analysis` (二手分析)。

### 2. `knowledge/models.jsonl` (具体型号)
每行一个 JSON 对象，描述市面典型机型：
```json
{
  "id": "MODEL-ACME-100",
  "brand": "ACME",
  "model": "AC-100",
  "family": "FAM-DESKTOP",
  "verification": "manufacturer_checked",
  "source_ids": ["SRC-MANUAL-01"],
  "specs": {
    "speed_rpm": [200, 3000],
    "weight_kg": 2.5,
    "modes": ["touch", "continuous"]
  },
  "notes": "常见台式机型"
}
```

### 3. `knowledge/concepts.jsonl` (实体与概念)
每行一个 JSON 对象，描述设备部件、操作概念：
```json
{
  "id": "DEV-001",
  "category": "device",
  "canonical": "标准设备名称",
  "aliases": ["别名1", "通俗叫法2", "英文简称"],
  "definition": "设备功能与作用的客观定义。",
  "source_ids": ["SRC-MANUAL-01"],
  "usage": "interpretation_only",
  "interview_assertion": false
}
```
- `interview_assertion` 必须为 `false`。

### 4. `knowledge/families.jsonl` (产品家族形态)
每行一个 JSON 对象，划分产品类型：
```json
{
  "id": "FAM-DESKTOP",
  "label": "台式可调速型",
  "aliases": ["台式款", "旋钮调速款"],
  "description": "形态特征与常见配置描述。",
  "sources": ["SRC-MANUAL-01"],
  "examples": ["ACME AC-100"]
}
```

### 5. `knowledge/hypotheses_NOT_RESPONDENT_FACTS.jsonl` (待验证假设)
**重要**：严禁作为受访者已知事实在访谈中直接宣称！
```json
{
  "id": "H01",
  "topic": "高温或长时间运行可能产生异味或发热",
  "category": "安全与稳定性",
  "report_F": 3,
  "report_S": 4,
  "priority_score": 12,
  "evidence_scope": "secondary_market_research",
  "evidence_note": "来源于电商差评与售后工单，尚未在此受访者处证实",
  "validation_focus": "使用时长、发热情况及散热体验",
  "source_ids": ["SRC-MANUAL-01"],
  "status": "unverified_in_interview",
  "asr_trigger": "only_after_participant_mention",
  "priming_allowed": false,
  "statistical_frequency_interpretation": false
}
```

### 6. `knowledge/usage.jsonl` (使用情景背景)
```json
{
  "id": "USE-001",
  "terms": ["点动", "手按启动", "轻触"],
  "text": "按压启动通常指容器下压触动微动开关工作；此处作为术语解释，不代表受访者设备具备该功能。",
  "source_type": "FIELD_CONTEXT",
  "source_ids": ["SRC-MANUAL-01"],
  "source_locator": "Section 3.2",
  "purposes": ["local_context", "planner"]
}
```

### 7. `asr/` 语音识别相关文件
- `hotwords.txt`: 纯文本，每行一个专有名词或易错词。
- `hotwords.csv`: 表头为 `term,category,boost_hint,language,trigger_context,notes`。`boost_hint` 权重为 1 到 5。
- `normalization_rules.json`: 结构为 `{"version": "0.1", "rules": [{"surface": ["错别字/口语"], "canonical": "标准词", "notes": "说明"}]}`。
- `phrase_hints_generic.json`: 结构为 `{"generic_hints": ["高频短语1", "高频搭配2"]}`。

### 8. `stimuli/` 视觉刺激材料
- `manifest.jsonl`: 清单对象，包含 `"interview_default": "hidden"`。
- `photo_index.csv`: 表头为 `id,category,title,brand,model,image_url,source_page,cache_target,download_status,license`。
- `photos/`: 存放真实拍摄或官方产品外观图，避免带有先入为主的问题指向。
"""

README_MD = """# 领域知识库标准模板 (Domain Knowledge Base Template)

欢迎使用访谈平台领域知识库标准模板。本模板为特定行业或产品的深度访谈提供专业的背景知识、形态分类、参数标准、ASR 语音热词以及视觉刺激素材。

## 目录结构说明

- `manifest.json`：知识库元信息声明（名称、领域、描述、主题别名及访谈指引文件路径）。
- `AGENTS.md`：知识库各文件结构定义与 AI Agent 执行规范。
- `knowledge/`：
  - `interview_guide.md`：面向 AI 访谈员的访谈指引（机型分类识别要点、自然探索方向与去预设诱导红线）。
  - `sources.jsonl`：资料来源登记（手册、标准、研报）。
  - `models.jsonl`：市面典型设备或产品型号与参数。
  - `concepts.jsonl`：专业术语、产品部件与核心概念。
  - `families.jsonl`：产品类别与形态划分。
  - `hypotheses_NOT_RESPONDENT_FACTS.jsonl`：访谈探索假设（严禁预设诱导）。
  - `usage.jsonl`：操作方式与应用背景说明。
- `asr/`：
  - `hotwords.txt` / `hotwords.csv`：ASR 语音识别热词（提升生僻词与品牌词识别率）。
  - `normalization_rules.json`：口语别名与错别字映射规则。
  - `phrase_hints_generic.json`：引导短语提示。
- `stimuli/`：
  - `manifest.jsonl`：辅助图片清单（默认 hidden）。
  - `photo_index.csv`：图片索引与来源。
  - `photos/`：本地实物图片存放目录。

## 如何导入平台

1. **打包压缩**：
   - 保持目录结构，将包含 `knowledge/`, `asr/`, `stimuli/` 及 `AGENTS.md`、`README.md` 的内容打包为 `.zip` 压缩包。
2. **管理端上传**：
   - 登录系统管理端 -> 进入“访谈主题管理” -> 在主题匹配知识库区域点击“上传新知识库”。
   - 填写知识库名称、描述，选择是否在平台内共享（默认私有）。
   - 上传成功后即可将主题绑定到该知识库。
"""

PHOTOS_README = """# 刺激材料图片存放目录 (stimuli/photos)

本目录用于存放实物产品、典型部件、操作界面等客观中立的辅助图片。

## 规范要求：
1. 图片格式支持: JPG, PNG, WebP。
2. 文件命名建议: `PHOTO-001.jpg`, `PHOTO-002.jpg` 等，需与 `photo_index.csv` 中的 `cache_target` 保持一致。
3. 图片选用原则:
   - 选用中立客观实物图片，避免带有夸张广告文字或情绪偏向性标注；
   - 所有图片在访谈中默认不主动展示（`interview_default: "hidden"`），仅在受访者主动要求或反复表达模糊时，由系统按需中立呈现。
"""

INTERVIEW_GUIDE_MD = """# 访谈指引：实验室混匀仪使用体验

本指引面向 AI 访谈员，用于在自然对话中把握探索重点与中立边界。

## 1. 建议优先自然了解的关键维度
- **设备形态与机型分类**（与 `knowledge/families.jsonl` 对应）：在前期自然对话中，了解受访者平时使用的具体形态，如有多种可顺带了解各自用途：
  - **迷你点动型**（便携款 / 微型款 / 按压款）：机身小巧，通常手持容器下压启动，定速或小范围可调。
  - **台式连续调速型**（台式款 / 旋钮款 / 标准型）：底座较重、配有点动/连续切换开关及调速旋钮。
- **使用场景与操作流程**：常见样本与容器类型（如离心管、EP 管、微孔板）、单次批量规模、使用频率及前后衔接步骤。
- **人机交互与实际感受**：启动方式（点动按压 vs 连续运转）、调速习惯、放置位置与日常维护体验。

## 2. 自然探索与追问建议
- 优先从受访者最近一次真实操作经历或最常遇到的实验任务切入，让受访者用自己的话描述。
- 当受访者提到模糊部位、操作动作或感受时，先做简短复述确认，再围绕具体场景、频率与判断依据做开放追问。
- 如受访者主动表达记不清外观/形态差异或愿意借助参考图辨认时，再按需调用相应辅助组件。

## 3. 去预设诱导红线
- 严禁预设“抖动”“手累”“发热”等痛点，不得将 `hypotheses_NOT_RESPONDENT_FACTS.jsonl` 中的待验证假设作为既定事实向受访者发问。
- 仅在受访者自发提及相关现象或困扰后，方可进行中立、开放的进一步了解。
"""

MANIFEST_DATA = {
    "schema_version": 1,
    "kb_id": "lab-mixer-template",
    "name": "实验室混匀仪领域知识库（标准模板）",
    "domain": "实验室混匀仪",
    "description": "面向实验室混匀仪深度访谈的标准领域知识库模板，包含典型机型分类、关键部件术语、操作场景背景、ASR 热词与默认隐藏的视觉参考素材。",
    "language": "zh",
    "topic_aliases": ["实验室混匀仪使用体验", "实验室混匀仪"],
    "interview_guide_file": "knowledge/interview_guide.md",
}


def build_template_zip(output_path: str | Path):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Example data
    sources_data = [
        {"id": "SRC-LAB-MANUAL-01", "type": "manufacturer_manual", "title": "标准实验室仪器操作指南与技术规范", "publisher": "实验室仪器标准化委员会", "date": "2026-01-01", "url": "https://example.org/manual.pdf", "notes": "通用基础规范，涵盖基础参数与常规操作流程", "trust": "standard_primary"},
        {"id": "SRC-FIELD-STUDY-01", "type": "user_report", "title": "实验室日常操作人员设备痛点与使用反馈记录", "publisher": "用户体验研究组", "date": "2026-02-15", "url": "", "notes": "田野观察与售后记录汇总", "trust": "secondary_analysis"},
    ]

    models_data = [
        {"id": "MODEL-STD-100", "brand": "StandardLab", "model": "SL-100", "family": "FAM-DESKTOP", "verification": "manufacturer_checked", "source_ids": ["SRC-LAB-MANUAL-01"], "specs": {"speed_range": [100, 3000], "capacity_ml": 50, "modes": ["touch", "continuous"]}, "notes": "标准台式设备型号"},
        {"id": "MODEL-MINI-01", "brand": "StandardLab", "model": "SL-Mini", "family": "FAM-MINI", "verification": "manufacturer_checked", "source_ids": ["SRC-LAB-MANUAL-01"], "specs": {"fixed_speed": 2800, "modes": ["touch"]}, "notes": "微型点动设备型号"},
    ]

    concepts_data = [
        {"id": "DEV-001", "category": "device", "canonical": "实验室混匀仪", "aliases": ["混匀机", "振荡混匀器", "样品混匀仪", "mixer"], "definition": "用于在实验室中快速混匀试管、离心管内液体的基础实验仪器。", "source_ids": ["SRC-LAB-MANUAL-01"], "usage": "interpretation_only", "interview_assertion": False},
        {"id": "PART-001", "category": "component", "canonical": "橡胶振荡头", "aliases": ["杯头", "接触头", "橡胶托", "橡皮头"], "definition": "位于仪器顶部与容器直接接触的弹性橡胶缓冲部件。", "source_ids": ["SRC-LAB-MANUAL-01"], "usage": "interpretation_only", "interview_assertion": False},
        {"id": "PART-002", "category": "component", "canonical": "调速旋钮", "aliases": ["转速旋钮", "旋钮", "调速轮"], "definition": "用于线性或分档调节电机运行转速的物理旋转部件。", "source_ids": ["SRC-LAB-MANUAL-01"], "usage": "interpretation_only", "interview_assertion": False},
    ]

    families_data = [
        {"id": "FAM-MINI", "label": "迷你点动型", "aliases": ["便携款", "微型款", "按压款"], "description": "机身小巧紧凑，主要通过手持试管下压接触头启动，通常为定速或小范围可调。", "sources": ["SRC-LAB-MANUAL-01"], "examples": ["StandardLab SL-Mini"]},
        {"id": "FAM-DESKTOP", "label": "台式连续调速型", "aliases": ["台式款", "旋钮款", "标准型"], "description": "配重较重底座稳固，配有模式切换开关（点动/连续运转）及无极调速旋钮。", "sources": ["SRC-LAB-MANUAL-01"], "examples": ["StandardLab SL-100"]},
    ]

    hypotheses_data = [
        {"id": "H01", "topic": "高转速下机身位移或抖动", "category": "运行稳定性", "report_F": 3, "report_S": 4, "priority_score": 12, "evidence_scope": "secondary_market_research", "evidence_note": "来源于早期用户售后反馈，尚未证实当前受访者具体遇到", "validation_focus": "高转速时设备的稳定性及台面贴合情况", "source_ids": ["SRC-FIELD-STUDY-01"], "status": "unverified_in_interview", "asr_trigger": "only_after_participant_mention", "priming_allowed": False, "statistical_frequency_interpretation": False},
        {"id": "H02", "topic": "长时间点动按压导致手部疲劳", "category": "人机工效", "report_F": 4, "report_S": 3, "priority_score": 12, "evidence_scope": "secondary_market_research", "evidence_note": "来源于大批量样本处理情境反馈", "validation_focus": "连续多管操作时的用力程度与手部不适感", "source_ids": ["SRC-FIELD-STUDY-01"], "status": "unverified_in_interview", "asr_trigger": "only_after_participant_mention", "priming_allowed": False, "statistical_frequency_interpretation": False},
    ]

    usage_data = [
        {"id": "USE-001", "terms": ["点动", "触压", "按下才转", "松手即停"], "text": "按压启动通常指容器向下施加压力触发微动开关工作，释放后自动停止；此处提供术语定义，不证明受访者所用机型具备此特性。", "source_type": "FIELD_CONTEXT", "source_ids": ["SRC-LAB-MANUAL-01"], "source_locator": "Section 2.1", "purposes": ["local_context", "planner"]},
        {"id": "USE-002", "terms": ["连续模式", "长开", "一直转"], "text": "连续模式指开关置于工作位后持续无手持运转；需配合特定夹具或底盘。", "source_type": "FIELD_CONTEXT", "source_ids": ["SRC-LAB-MANUAL-01"], "source_locator": "Section 2.2", "purposes": ["local_context", "planner"]},
    ]

    hotwords_txt = "\n".join([
        "混匀仪", "振荡器", "离心管", "EP管", "调速旋钮",
        "点动模式", "连续运行", "转速", "配重底座", "吸盘脚",
        "微孔板", "试管架", "StandardLab",
    ]) + "\n"

    hotwords_csv = (
        "term,category,boost_hint,language,trigger_context,notes\n"
        "混匀仪,product_primary,5,zh-CN,always,通用设备名\n"
        "振荡器,product_primary,5,zh-CN,always,通用设备名\n"
        "离心管,container,4,zh-CN,always,常见实验容器\n"
        "EP管,container,4,zh-CN,always,常见实验容器\n"
        "调速旋钮,component,4,zh-CN,always,操作部件\n"
        "点动模式,action,4,zh-CN,always,运行方式\n"
        "连续运行,action,4,zh-CN,always,运行方式\n"
        "吸盘脚,component,3,zh-CN,always,底座部件\n"
        "StandardLab,brand,5,en,always,品牌示例\n"
    )

    normalization_rules = {
        "version": "0.1",
        "warnings": [
            "保留逐字 ASR 原文，规范化规则仅供后台实体消歧与检索映射，不覆盖受访者原始逐字稿。"
        ],
        "rules": [
            {
                "surface": ["混匀机", "振荡混匀器", "样品混匀仪"],
                "canonical": "实验室混匀仪",
                "notes": "设备名称归一"
            },
            {
                "surface": ["橡皮头", "接触头", "橡胶托"],
                "canonical": "橡胶振荡头",
                "notes": "部件名称归一"
            }
        ]
    }

    phrase_hints_generic = {
        "generic_hints": [
            "使用混匀仪混匀",
            "调节转速旋钮",
            "点动模式下按压",
            "连续运转十几秒",
            "离心管液体混匀"
        ]
    }

    manifest_data = [
        {
            "id": "VIS-001",
            "title": "设备整体形态中性参照",
            "type": "photo_collection",
            "url": "",
            "license": "standard_lab_research_reference",
            "source_ids": ["SRC-LAB-MANUAL-01"],
            "depicts": ["设备外观", "振荡头", "调速旋钮", "开关"],
            "context": "受访者提及某部件但言语表达不清",
            "trigger": "user_requests_visual_reference_or_repeated_ambiguity",
            "priming_level": "low",
            "interview_default": "hidden",
            "photo_ids": ["PHOTO-001"],
            "notes": "客观参照图，不得作为预设结论展示。"
        },
        {
            "id": "PHOTO-001",
            "title": "标准台式混匀仪正面外观",
            "type": "real_product_photo",
            "image_url": "",
            "source_page": "",
            "cache_target": "stimuli/photos/PHOTO-001.jpg",
            "license": "standard_lab_research_reference",
            "brand": "StandardLab",
            "model": "SL-100",
            "download_status": "unloaded_placeholder",
            "interview_default": "hidden",
            "description_is_not_participant_fact": True
        }
    ]

    photo_index_csv = (
        "id,category,title,brand,model,image_url,source_page,cache_target,download_status,license\n"
        "PHOTO-001,devices,标准台式混匀仪正面外观,StandardLab,SL-100,,https://example.org,stimuli/photos/PHOTO-001.jpg,unloaded_placeholder,standard_lab_research_reference\n"
    )

    def to_jl(items):
        return "\n".join(json.dumps(x, ensure_ascii=False) for x in items) + "\n"

    # Create zip in memory
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST_DATA, ensure_ascii=False, indent=2) + "\n")
        zf.writestr("AGENTS.md", AGENTS_MD)
        zf.writestr("README.md", README_MD)
        zf.writestr("knowledge/interview_guide.md", INTERVIEW_GUIDE_MD)
        zf.writestr("knowledge/sources.jsonl", to_jl(sources_data))
        zf.writestr("knowledge/models.jsonl", to_jl(models_data))
        zf.writestr("knowledge/concepts.jsonl", to_jl(concepts_data))
        zf.writestr("knowledge/families.jsonl", to_jl(families_data))
        zf.writestr("knowledge/hypotheses_NOT_RESPONDENT_FACTS.jsonl", to_jl(hypotheses_data))
        zf.writestr("knowledge/usage.jsonl", to_jl(usage_data))
        zf.writestr("asr/hotwords.txt", hotwords_txt)
        zf.writestr("asr/hotwords.csv", hotwords_csv)
        zf.writestr("asr/normalization_rules.json", json.dumps(normalization_rules, ensure_ascii=False, indent=2))
        zf.writestr("asr/phrase_hints_generic.json", json.dumps(phrase_hints_generic, ensure_ascii=False, indent=2))
        zf.writestr("stimuli/manifest.jsonl", to_jl(manifest_data))
        zf.writestr("stimuli/photo_index.csv", photo_index_csv)
        zf.writestr("stimuli/photos/README.md", PHOTOS_README)

    data = buf.getvalue()
    output_path.write_bytes(data)
    print(f"Template successfully written to {output_path} ({len(data)} bytes)")
    return data


if __name__ == "__main__":
    current_dir = Path(__file__).resolve().parent
    zip_path = current_dir / "knowledge_base_template.zip"
    build_template_zip(zip_path)
