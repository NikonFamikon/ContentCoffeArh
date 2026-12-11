"""Проверенные факты о безалкогольных напитках и резервные тексты.

База фактов расширяется редактором. Модель пересказывает один факт, а не
придумывает новые. Все факты — только про кофе, чай, какао и молоко.
"""
from __future__ import annotations

import hashlib
import random

from . import db

FACTS: list[tuple[str, str]] = [
    ("Эспрессо готовят, пропуская горячую воду под давлением через мелко смолотый кофе.",
     "https://www.aboutcoffee.org/brewing/espresso/"),
    ("Капучино — это эспрессо с горячим молоком и молочной пеной.",
     "https://www.aboutcoffee.org/brewing/espresso/"),
    ("В латте обычно больше молока и тоньше слой пены, чем в капучино.",
     "https://www.starbucksathome.com/brewing-guides/at-home-tips/cappuccino-latte-flat-white-comparison"),
    ("Флэт уайт делают на двойном эспрессо с тонким слоем микропены.",
     "https://www.starbucksathome.com/brewing-guides/at-home-tips/cappuccino-latte-flat-white-comparison"),
    ("Колд-брю получают длительным настаиванием кофе в прохладной воде, а не охлаждением горячего напитка.",
     "https://www.aboutcoffee.org/brewing/cold-brew-coffee/"),
    ("Во френч-прессе кофе настаивается в воде, после чего гущу отделяют поршнем с сеткой.",
     "https://www.aboutcoffee.org/brewing/french-press-coffee/"),
    ("В мока-пот пар создаёт давление и поднимает воду через слой молотого кофе.",
     "https://www.aboutcoffee.org/brewing/moka-pot/"),
    ("Аэропресс сочетает настаивание кофе в воде и продавливание через фильтр.",
     "https://www.aboutcoffee.org/brewing/aeropress/"),
    ("При обжарке зёрна теряют влагу, меняют цвет, а вкус и аромат развиваются под действием нагрева.",
     "https://www.aboutcoffee.org/beans/roasts/"),
    ("Арабика и робуста — разные виды кофе: Coffea arabica и Coffea canephora.",
     "https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:747038-1"),
    ("Робуста обычно содержит больше кофеина, чем арабика.",
     "https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:747038-1"),
    ("Кофейные зёрна — семена внутри плодов кофейного дерева, которые называют кофейными вишнями.",
     "https://www.aboutcoffee.org/origins/what-is-coffee/"),
    ("На одном кофейном дереве могут одновременно быть цветы, зелёные и спелые плоды.",
     "https://www.aboutcoffee.org/origins/what-is-coffee/"),
    ("История о пастухе Калди и его козах — легенда о появлении кофе, а не документальное событие.",
     "https://www.aboutcoffee.org/origins/history-of-coffee/"),
    ("К XV веку кофе выращивали на территории современного Йемена.",
     "https://www.aboutcoffee.org/origins/history-of-coffee/"),
    ("Ранние кофейни Ближнего Востока были местами общения, обсуждения новостей и игры в шахматы.",
     "https://www.aboutcoffee.org/origins/history-of-coffee/"),
    ("Арабика происходит из Эфиопии, где кофейные деревья растут в дикой природе.",
     "https://www.aboutcoffee.org/origins/what-is-coffee/"),
    ("Зелёный и чёрный чай получают из одного растения Camellia sinensis; различается обработка листьев.",
     "https://herbaria.plants.ox.ac.uk/bol/plants400/Profiles/CD/Camellia"),
    ("Тип чая во многом зависит от степени окисления листа при обработке.",
     "https://www.ift.org/food-technology-magazine/processing-how-tea-is-processed"),
    ("Белый чай обрабатывают минимально: листья подвяливают и сушат.",
     "https://www.tea.co.uk/types-of-tea"),
    ("Улун — частично окисленный чай, поэтому занимает место между зелёным и чёрным.",
     "https://www.tea.co.uk/types-of-tea"),
    ("Пуэр проходит постферментацию и часто прессуется в блины или кирпичи.",
     "https://www.tea.co.uk/types-of-tea"),
    ("Матча — это чайные листья, измельчённые в порошок; перед сбором кусты затемняют.",
     "https://www.tea.co.uk/types-of-tea"),
    ("Какао-бобы ферментируют и сушат до обжарки — от этого зависит вкус будущего какао.",
     "https://www.icco.org/faq/"),
    ("После ферментации какао-бобы сушат, чтобы снизить влажность перед хранением и переработкой.",
     "https://www.icco.org/harvesting-post-harvest-new/"),
    ("Какао-порошок получают после прессования какао-массы, когда из неё частично удаляют масло.",
     "https://www.icco.org/faq/"),
    ("Молочная пена образуется при взбивании молока воздухом; белки помогают пузырькам держаться.",
     "https://www.baristainstitute.com/"),
    ("Молоко для кофе обычно прогревают примерно до 60–65 °C: перегрев ухудшает вкус.",
     "https://www.baristainstitute.com/"),
    ("Кофеин из кофе удаляют до обжарки — водой, растворителями или углекислым газом.",
     "https://www.aboutcoffee.org/coffee-facts/decaffeination/"),
    ("Турецкий кофе варят в джезве из очень мелкого помола и подают вместе с гущей.",
     "https://ich.unesco.org/en/RL/turkish-coffee-culture-and-tradition-00645"),
    ("Раф — кофейный напиток, где эспрессо, сливки и сахар взбивают вместе.",
     "https://ru.wikipedia.org/wiki/Раф_(кофе)"),
    ("Крема на эспрессо — это пена из масел и углекислого газа, а не «сливки».",
     "https://www.aboutcoffee.org/brewing/espresso/"),
    ("Айс-американо и колд-брю готовят по-разному: второе настаивают в холодной воде.",
     "https://www.aboutcoffee.org/brewing/cold-brew-coffee/"),
    ("Помол и время заваривания влияют на экстракцию: от них зависит вкус напитка.",
     "https://www.aboutcoffee.org/brewing/"),
    ("В кофейнях для эспрессо обычно используют смеси арабики и робусты или чистую арабику.",
     "https://www.aboutcoffee.org/beans/"),
]

MORNING_FALLBACKS = [
    "Доброе утро, друзья! ☀️\n\nМы знаем, что сделает это утро ещё лучше, — стаканчик согревающего, ароматного капучино от бариста кофейни 1638. Заглядывайте!",
    "Доброе утро! ☕️\n\nНачните день с любимого капучино: тёплое молоко, мягкая пенка и аромат свежего кофе. Бариста 1638 уже за стойкой.",
    "Утро добрым бывает! Особенно с капучино из 1638 ☀️\n\nСогревающий, ароматный, с бархатной пенкой — заходите за своим стаканчиком.",
    "Доброе утро, друзья! 🌤\n\nЕсли утро пока не проснулось, ему поможет капучино от бариста кофейни 1638. Тёплый, ароматный и очень уютный.",
    "Просыпайтесь — утро уже пахнет кофе! ☕️\n\nВ 1638 ждёт согревающий капучино с мягкой молочной пенкой. Хорошего дня!",
    "Доброе утро! ☀️\n\nМаленький ритуал для большого дня: стаканчик ароматного капучино от бариста 1638. Начнём утро правильно?",
    "Утро, кофе, 1638 — отличная компания ☕️\n\nЗаходите за согревающим капучино: бариста уже готовит первую порцию.",
    "Доброе утро, друзья! 🌿\n\nПусть день начнётся с тёплого капучино от бариста кофейни 1638 — ароматного, нежного и сделанного с заботой.",
    "С добрым утром! ☕️\n\nМы уже включили кофемашину: в 1638 вас ждёт согревающий капучино и хорошее настроение на весь день.",
    "Доброе утро! ☀️\n\nСтаканчик ароматного капучино от бариста 1638 — маленькая радость, с которой день идёт легче. Ждём вас!",
]

FACT_INTROS = [
    "☕️ Факт дня",
    "Интересный факт о напитках",
    "А вы знали?",
    "Кофейная шпаргалка",
]


def fact_hash(fact: str) -> str:
    return hashlib.sha1(fact.encode("utf-8")).hexdigest()[:12]


async def pick_fact() -> tuple[str, str, str]:
    """Возвращает факт, источник и хэш, по возможности ещё не использованный."""
    used = await db.used_fact_hashes()
    pool = [item for item in FACTS if fact_hash(item[0]) not in used]
    if not pool:
        await db.reset_facts()
        pool = FACTS
    fact, source = random.choice(pool)
    return fact, source, fact_hash(fact)


def morning_fallback() -> str:
    return random.choice(MORNING_FALLBACKS)


def fact_fallback(fact: str, cta: str) -> str:
    return f"{random.choice(FACT_INTROS)}\n\n{fact}\n\n{cta}".strip()


def count_facts() -> int:
    return len(FACTS)
