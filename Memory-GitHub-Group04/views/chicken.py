from base64 import b64encode
from pathlib import Path

import streamlit as st

from core.rewards import FEED_COST, SURVIVAL_DAYS

ASSETS = Path(__file__).with_name("assets")


@st.cache_data
def sprite_uri(filename):
    path = ASSETS / filename
    media_type = "image/jpeg" if path.suffix == ".jpg" else "image/png"
    return f"data:{media_type};base64," + b64encode(path.read_bytes()).decode("ascii")


def chicken(db, user, today):
    st.title("吉伊小屋")
    balance = db.coins(user)
    pet = db.chicken(user, today)
    alive = bool(pet and pet["alive"])
    level = pet["level"] if pet else 0
    title = pet["stage"] if alive else ("吉伊已饿死" if pet else "领养你的吉伊")
    detail = (f"下一次喂食需早于 {pet['deadline']:%m月%d日}" if alive
              else "免费领养，开启吉伊的成长旅程。")
    image = sprite_uri("chiikawa-duck.png" if level == 1 else "chiikawa-stages.png")
    photo = f"chiikawa-photo chiikawa-level-{level}"
    if pet and not alive:
        photo += " chiikawa-expired"
    st.html(f"""
        <section class="chicken-pasture">
            <div class="{photo}"><img src="{image}" alt="吉伊成长造型"></div>
            <h2>{title}</h2><p>{detail}</p>
        </section>
    """)
    left, right = st.columns(2)
    left.metric("可用金币", balance)
    right.metric("已喂食", f"{pet['feedings'] if pet else 0} 次")

    if not alive:
        if st.button("免费领养吉伊", type="primary"):
            db.adopt_chicken(user, today)
            st.rerun()
    else:
        feedings = pet["feedings"]
        if level < 3:
            unlock = ("抱抱小鸭", "读书吉伊", "探险吉伊")[level]
            remaining = 3 - feedings % 3
            st.progress((3 - remaining) / 3, text=f"再喂 {remaining} 次解锁「{unlock}」")
        if st.button(f"喂食 · {FEED_COST} 金币", type="primary", disabled=balance < FEED_COST):
            try:
                db.feed_chicken(user, today)
            except ValueError as error:
                st.error(str(error))
            else:
                st.rerun()

    with st.expander("金币与成长规则"):
        st.markdown(f"""
- 答对一道学习、复习或智能助手题，获得 1 枚金币。
- 每次喂食花费 {FEED_COST} 枚金币，第 3、6、9 次分别解锁抱鸭、读书、探险造型。
- 自领养或上次喂食日起，到了第 {SURVIVAL_DAYS} 天仍未喂食，吉伊会饿死。可以免费领养新的吉伊。
        """)

