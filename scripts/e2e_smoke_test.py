from __future__ import annotations

from pathlib import Path

from app.models import Project
from app.services.asset_parser import characters_from_payload, props_from_payload, scenes_from_payload
from app.services.model_client import GeekNowClient, GeekNowConfig
from app.services.prompt_builder import build_asset_image_prompt, build_character_image_prompt
from app.storage.project_store import save_project
from app.storage.settings_store import load_settings


NOVEL_TEXT = """
雾城入秋后的第一场雨落在午夜。年轻的修钟师许知微背着黑色工具箱，沿着潮湿的石板路走向北区的旧钟楼。她是城里少数能听懂机械心跳的人，传说只要她把耳朵贴近齿轮，就能知道一座钟是否藏着秘密。

钟楼门口站着巡夜队长韩烬。他披着深灰雨衣，腰间挂着一盏蓝焰提灯，神情比雨夜更冷。韩烬告诉许知微，钟楼已经停摆七天，每到凌晨两点，楼顶却会响起不存在的第十三声钟鸣。今晚议会派了记录员白栀随行。白栀穿米色长裙，戴圆框眼镜，怀里抱着银扣笔记本，负责把所有异常写进档案。

三人推门进入钟楼大厅。大厅里有一群避雨的码头工人，他们围着铁皮火炉低声说话；两个卖花的小姑娘缩在墙角，篮子里还剩几束湿漉漉的白玫瑰；老看门人罗伯拄着木杖，反复擦拭一枚黄铜钥匙。许知微注意到钥匙上刻着一只闭眼乌鸦。

钟楼内部像一头沉睡巨兽。墙上挂满生锈摆锤，楼梯盘旋向上，空气里有煤油、雨水和旧纸的味道。许知微换上便于攀爬的短夹克，把长发束进皮扣。她打开工具箱，里面整齐放着银色音叉、细齿螺丝刀、放大镜和一卷红线。韩烬举起蓝焰提灯，火光照出齿轮间一层不自然的黑霜。

他们在二层档案室发现一幅褪色地图。地图标出钟楼地下室、议会厅、旧码头和一条被封死的排水渠。白栀翻到旧档案，读出三十年前的事故记录：一名钟匠在暴雨夜失踪，只留下半枚裂开的怀表。许知微把怀表与黄铜钥匙放在一起，忽然听见楼顶传来轻微的咔哒声。

凌晨两点将近，群众们被罗伯带到大厅中央。码头工人举着铁钩，卖花姑娘抱紧花篮，所有人都望着天花板。第十二声钟鸣落下后，整座钟楼安静得像被水淹没。下一秒，第十三声响起，蓝焰提灯猛地熄灭，墙上的黑霜汇成一行字：把钥匙还给乌鸦。

许知微没有退后。她用红线缠住主齿轮，把银色音叉敲在怀表裂缝上。清亮的震动穿过钟楼，黑霜纷纷碎裂。韩烬拔出短刀守在楼梯口，白栀快速记录每一个符号。最后，许知微把黄铜钥匙插入钟盘背面的暗孔，旧钟楼重新开始转动。雨停时，楼顶的乌鸦雕像睁开了眼睛，但这一次，它没有再敲响第十三声。
""".strip()


def main() -> int:
    settings = load_settings()
    client = GeekNowClient(
        GeekNowConfig(
            api_key=settings.api_key,
            base_url=settings.base_url,
            language_model=settings.language_model,
            image_model=settings.image_model,
            image_size="1:1",
            group=settings.group,
        )
    )

    root = Path(__file__).resolve().parents[1]
    output_dir = root / "test_outputs" / "e2e_smoke"
    output_dir.mkdir(parents=True, exist_ok=True)

    payload = client.extract_assets(NOVEL_TEXT)
    characters = characters_from_payload(payload)
    scenes = scenes_from_payload(payload)
    props = props_from_payload(payload)

    project = Project(
        novel_text=NOVEL_TEXT,
        global_style="写实电影概念设计，黑色主色调，高级质感，干净构图",
        image_output_dir=str(output_dir),
        characters=characters,
        scenes=scenes,
        props=props,
    )
    save_project(project, output_dir / "e2e_smoke_project.novelasset.json")

    if not characters or not characters[0].outfits:
        raise RuntimeError("No character outfit extracted.")
    if not scenes:
        raise RuntimeError("No scene extracted.")
    if not props:
        raise RuntimeError("No prop extracted.")

    character = characters[0]
    outfit = character.outfits[0]
    scene = scenes[0]
    prop = props[0]

    character_path = client.generate_image(
        build_character_image_prompt(project, character, outfit),
        output_dir / "character_test.png",
    )
    scene_path = client.generate_image(
        build_asset_image_prompt(project, scene, "scene"),
        output_dir / "scene_test.png",
    )
    prop_path = client.generate_image(
        build_asset_image_prompt(project, prop, "prop"),
        output_dir / "prop_test.png",
    )

    print(f"characters={len(characters)}")
    print(f"scenes={len(scenes)}")
    print(f"props={len(props)}")
    print("character_sample=" + character.name + "/" + outfit.name)
    print("scene_sample=" + scene.name)
    print("prop_sample=" + prop.name)
    print(f"character_image={character_path}")
    print(f"scene_image={scene_path}")
    print(f"prop_image={prop_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
