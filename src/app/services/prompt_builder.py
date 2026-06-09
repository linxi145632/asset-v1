from __future__ import annotations

from app.models import Asset, Character, Outfit, Project


def build_asset_extraction_prompt(novel_text: str) -> str:
    return f"""
你是专业的小说视觉资产整理师。请从下面约 1 万字小说或剧本中提取视觉制作需要的人物、场景和道具资产。

重要规则：
1. 人物需要提取主角、配角和群众角色；只要正文中出现过并具备可命名、可描述或可作为画面资产使用的人物，都应进入 characters。
2. 人物需要根据正文识别不同服饰版本，同一人物放在 outfits 数组下。
3. 场景需要提取所有出现过的场景。
4. 道具需要提取所有出现过的道具。
5. 每个资产只需要返回名称和图片提示词。
6. prompt 字段要适合后续生图，使用中文，包含正文依据、外观、氛围、构图和风格相关视觉细节。
7. 不要编造正文没有依据的重要信息；不确定时只写正文能支持的内容。
8. 只返回 JSON，不要返回解释文字。

返回 JSON 格式：
{{
  "characters": [
    {{
      "name": "人物名称",
      "prompt": "人物基础生图提示词，包含身份、外貌、气质、关键关系和画面资产细节",
      "outfits": [
        {{
          "name": "服饰版本名称",
          "prompt": "该服饰版本生图提示词，包含服饰、姿态和角色设定图要求"
        }}
      ]
    }}
  ],
  "scenes": [
    {{
      "name": "场景名称",
      "prompt": "场景生图提示词"
    }}
  ],
  "props": [
    {{
      "name": "道具名称",
      "prompt": "道具生图提示词"
    }}
  ]
}}

小说正文：
{novel_text}
""".strip()


def build_character_image_prompt(project: Project, character: Character, outfit: Outfit) -> str:
    return f"""
全局美术风格：{project.global_style}

人物名称：{character.name}
人物身份：{character.role}
性别：{character.gender}
年龄段：{character.age}
外貌：{character.appearance}
性格气质：{character.personality}
人物关系：{character.relationships}
人物基础提示词：{character.prompt}

当前服饰版本：{outfit.name}
服饰描述：{outfit.description}
服饰提示词：{outfit.prompt}

画面要求：
1. 必须是纯白色背景，不能使用黑色、灰色、渐变、阴影背景；这个要求优先级高于全局美术风格。
2. 单张 PNG 构图。
3. 左侧是人物正面大头照。
4. 右侧是人物三视图，包含正面、侧面、背面。
5. 保持同一个人物的五官、发型、体型、服装一致。
6. 画面干净，适合作为角色设定图。
""".strip()


def build_asset_image_prompt(project: Project, asset: Asset, kind: str) -> str:
    label = "场景" if kind == "scene" else "道具"
    return f"""
全局美术风格：{project.global_style}

资产类型：{label}
名称：{asset.name}
分类：{asset.type}
描述：{asset.description}
关键元素：{asset.key_elements}
氛围：{asset.atmosphere}
所属或位置：{asset.location_or_owner}
用途：{asset.usage}
资产提示词：{asset.prompt}

画面要求：
1. 生成单张 PNG。
2. 主体清晰，适合视觉资产参考。
3. 遵守全局美术风格。
""".strip()
