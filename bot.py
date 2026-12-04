import requests
import os
import random
import time
import re
from datetime import datetime, timedelta, timezone

VK_SERVICE_TOKEN = os.getenv("VK_SERVICE_TOKEN")
VK_COMMUNITY_TOKEN = os.getenv("VK_COMMUNITY_TOKEN")

# ID сообщества (положительное число, без минуса), к которому подключён VK Donut.
# Если не задан — бот работает как раньше, только для FREE_USER_IDS.
VK_GROUP_ID = os.getenv("VK_GROUP_ID", "").strip().lstrip("-")

# Бесплатный доступ: вы, подруга и все, кого добавите в secret USER_IDS вручную.
FREE_USER_IDS = [u.strip() for u in os.getenv("USER_IDS", "").split(",") if u.strip()]

MY_ID = FREE_USER_IDS[0] if len(FREE_USER_IDS) > 0 else None
FRIEND_ID = FREE_USER_IDS[1] if len(FREE_USER_IDS) > 1 else None

# Пользователи, которым нельзя написать (не разрешили сообщения / чёрный список).
# Заполняется по ходу работы, чтобы не слать им запросы повторно на каждый пост.
UNREACHABLE = set()

# Коды ошибок messages.send: 900 - в чёрном списке, 901 - не разрешил сообщения
# от сообщества, 902 - ограничения приватности, 917 - нет доступа к диалогу.
UNREACHABLE_ERROR_CODES = {900, 901, 902, 917}

API_VERSION = "5.199"

UTC_PLUS_5 = timezone(timedelta(hours=5))

SENT_FILE = "sent_posts.txt"
GROUPS_FILE = "groups.txt"

DAYS_LIMIT = 3
SPECIAL_GROUP_HOURS_LIMIT = 48

ALWAYS_SEND_GROUPS = {
    "218412300",
    "postcrosserfandomclub"
}

KEYWORDS = [
    "обмен открыт",
    "обмен открыток",
    "открыт обмен",
    "#постобмена",
    "#пост_обмена",

    "ищу обмен",
    "ищу обмены",
    "кто на обмен",
    "готова к обмену",
    "готов к обмену",

    "обмен в комментариях",
    "обмены в комментариях",
    "обмены под постом",
    "ищите обмены в комментариях",

    "меняюсь",
    "меняюсь на",
    "обменяю",
    "обменяю на",

    "swap",
    "удачных обменов"
]

POST_EXCHANGE_REGEX = re.compile(
    r"(\bпост\w*[^.!?]{0,40}обмен\w*|\bобмен\w*[^.!?]{0,40}пост\w*)",
    re.IGNORECASE
)

# "оставляйте ссылки на свои обменники в комментариях":
# слова "остав..." и "обменник..." рядом (в одном предложении), в любом порядке.
# Текст перед проверкой приводится к нижнему регистру и "ё" заменяется на "е".
LEAVE_LINKS_REGEX = re.compile(
    r"(\bостав\w*[^.!?]{0,60}\bобменник\w*|\bобменник\w*[^.!?]{0,60}\bостав\w*)",
    re.IGNORECASE
)

# "найти данную открытку себе в коллекцию":
# по порядку "найти" -> "открытк..." -> "коллекци..." в одном предложении.
# Формы "найден/найдено" (обмен найден) не подходят, только найти/найду/найдете и т.п.
FIND_IN_COLLECTION_REGEX = re.compile(
    r"\b(?:найт\w*|найд(?:у|е[тшм]|ите)\w*|наш(?:л|ел)\w*)"
    r"[^.!?]{0,40}\bоткрытк\w*"
    r"[^.!?]{0,40}\bколлекци\w*",
    re.IGNORECASE
)


def log(message):
    now = datetime.now(UTC_PLUS_5).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {message}")


def normalize_text(text):
    text = text.lower()
    text = text.replace("ё", "е")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def contains_keyword(text):
    text_norm = normalize_text(text)

    if POST_EXCHANGE_REGEX.search(text_norm):
        return True

    if LEAVE_LINKS_REGEX.search(text_norm):
        return True

    if FIND_IN_COLLECTION_REGEX.search(text_norm):
        return True

    for word in KEYWORDS:
        if word in text_norm:
            return True

    return False


def normalize_group_name(group):
    group = group.strip()
    group = group.replace("https://vk.com/", "")
    group = group.replace("http://vk.com/", "")
    group = group.replace("vk.com/", "")
    group = group.strip("/")
    return group.lower()


def is_always_send_group(group):
    return normalize_group_name(group) in ALWAYS_SEND_GROUPS


def load_groups():
    with open(GROUPS_FILE, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def load_sent_posts():
    if not os.path.exists(SENT_FILE):
        return set()

    with open(SENT_FILE, "r", encoding="utf-8") as f:
        return set(line.strip() for line in f)


def save_sent_posts(posts):
    with open(SENT_FILE, "w", encoding="utf-8") as f:
        for p in posts:
            f.write(p + "\n")


def is_recent(post_date):
    post_time = datetime.fromtimestamp(post_date)
    limit = datetime.now() - timedelta(days=DAYS_LIMIT)
    return post_time >= limit


def is_recent_special(post_date):
    post_time = datetime.fromtimestamp(post_date)
    limit = datetime.now() - timedelta(hours=SPECIAL_GROUP_HOURS_LIMIT)
    return post_time >= limit


def get_posts(group):
    url = "https://api.vk.com/method/wall.get"

    clean_group = normalize_group_name(group)

    params = {
        "access_token": VK_SERVICE_TOKEN,
        "v": API_VERSION,
        "count": 30
    }

    if clean_group.isdigit():
        params["owner_id"] = f"-{clean_group}"
    elif clean_group.startswith("club") and clean_group[4:].isdigit():
        params["owner_id"] = f"-{clean_group[4:]}"
    elif clean_group.startswith("public") and clean_group[6:].isdigit():
        params["owner_id"] = f"-{clean_group[6:]}"
    else:
        params["domain"] = clean_group

    response = requests.get(url, params=params).json()

    if "error" in response:
        log(f"Ошибка получения постов из {group}: {response['error']}")
        return None

    return response["response"]["items"]


def get_group_name(group):
    url = "https://api.vk.com/method/groups.getById"

    clean_group = normalize_group_name(group)

    if clean_group.startswith("club") and clean_group[4:].isdigit():
        group_id = clean_group[4:]
    elif clean_group.startswith("public") and clean_group[6:].isdigit():
        group_id = clean_group[6:]
    else:
        group_id = clean_group

    params = {
        "access_token": VK_SERVICE_TOKEN,
        "v": API_VERSION,
        "group_id": group_id
    }

    response = requests.get(url, params=params).json()

    if "error" in response:
        return group

    data = response.get("response")

    if isinstance(data, dict):
        groups = data.get("groups", [])
        if groups:
            return groups[0].get("name", group)

    if isinstance(data, list):
        if data:
            return data[0].get("name", group)

    return group


def get_donut_ids():
    """Возвращает vk_id действующих платных подписчиков (донов) сообщества."""
    if not VK_GROUP_ID:
        log("VK_GROUP_ID не задан, платные подписчики не проверяются")
        return []

    url = "https://api.vk.com/method/groups.getMembers"

    donut_ids = []
    offset = 0

    while True:
        params = {
            "access_token": VK_COMMUNITY_TOKEN,
            "v": API_VERSION,
            "group_id": VK_GROUP_ID,
            "filter": "donut",
            "count": 1000,
            "offset": offset
        }

        try:
            response = requests.get(url, params=params, timeout=30).json()
        except requests.RequestException as e:
            log(f"Ошибка сети при получении донов: {e}")
            return donut_ids

        if "error" in response:
            log(f"Ошибка получения донов: {response['error']}")
            return donut_ids

        data = response["response"]
        items = data.get("items", [])

        donut_ids.extend(str(i) for i in items)
        offset += len(items)

        if not items or offset >= data.get("count", 0):
            break

        time.sleep(0.4)

    return donut_ids


def build_recipients():
    """Бесплатные пользователи + платные подписчики без дублей."""
    donut_ids = get_donut_ids()

    recipients = list(FREE_USER_IDS)
    for uid in donut_ids:
        if uid not in recipients:
            recipients.append(uid)

    paid_only = len(recipients) - len(FREE_USER_IDS)

    log(f"Бесплатных получателей: {len(FREE_USER_IDS)}")
    log(f"Донов всего: {len(donut_ids)}")

    return recipients, donut_ids


def send_message(text, target_ids):
    url = "https://api.vk.com/method/messages.send"

    for uid in target_ids:
        uid = str(uid).strip()

        if uid in UNREACHABLE:
            continue

        params = {
            "access_token": VK_COMMUNITY_TOKEN,
            "v": API_VERSION,
            "peer_id": uid,
            "random_id": random.randint(1, 2**31 - 1),
            "message": text
        }

        try:
            response = requests.get(url, params=params, timeout=30).json()
        except requests.RequestException as e:
            log(f"Ошибка сети при отправке пользователю {uid}: {e}")
            time.sleep(0.4)
            continue

        error = response.get("error")

        if error:
            code = error.get("error_code")

            if code in UNREACHABLE_ERROR_CODES:
                UNREACHABLE.add(uid)
                log(f"Пользователю {uid} нельзя написать (код {code}), пропускаю до конца запуска")
            else:
                log(f"Ошибка отправки пользователю {uid}: {error}")

        time.sleep(0.4)


def main():
    start_time = time.time()

    log("🚀 Запуск бота")

    groups = load_groups()
    sent_posts = load_sent_posts()
    recipients, donut_ids = build_recipients()

    if not recipients:
        log("Нет получателей: проверьте USER_IDS и VK_GROUP_ID")
        return

    intro_sent = False

    total_groups = 0
    error_groups = 0
    found_posts = 0

    for group in groups:
        total_groups += 1

        log(f"🔍 Проверяем группу {group}")

        posts = get_posts(group)

        if posts is None:
            error_groups += 1
            continue

        posts = sorted(posts, key=lambda x: x["date"])

        group_name = None
        always_send = is_always_send_group(group)

        for post in posts:
            post_id = f"{post['owner_id']}_{post['id']}"

            if post_id in sent_posts:
                continue

            if always_send:
                if not is_recent_special(post["date"]):
                    continue
                matched = True
            else:
                if not is_recent(post["date"]):
                    continue
                matched = contains_keyword(post.get("text", ""))

            if matched:

                if group_name is None:
                    group_name = get_group_name(group)

                if not intro_sent:
                    send_message("Привет! Найдены новые посты", recipients)

                    # Персональные сообщения только для владельца и подруги
                    if MY_ID:
                        send_message(
                            "Ищу обмен\n"
                            "https://vk.ru/kate_dani999",
                            target_ids=[MY_ID]
                        )

                        send_message(
                            "Ищу обмен\n"
                            "https://vk.ru/wall-228489482_13",
                            target_ids=[MY_ID]
                        )

                    if FRIEND_ID:
                        send_message(
                            "Ищу\n"
                            "https://vk.ru/wall-239325325_8",
                            target_ids=[FRIEND_ID]
                        )

                    intro_sent = True

                found_posts += 1

                link = f"https://vk.com/wall{post_id}"

                message = (
                    f"📬 Сообщение №{found_posts}\n"
                    f"Группа: {group_name}\n"
                    f"{link}"
                )

                send_message(message, recipients)

                sent_posts.add(post_id)

        time.sleep(0.5)

    save_sent_posts(sent_posts)

    log("========== ОТЧЕТ ==========")
    log(f"Проверено групп: {total_groups}")
    log(f"Ошибок доступа: {error_groups}")
    log(f"Найдено новых постов: {found_posts}")
    log(f"Получателей: {len(recipients)}, из них Доны: {len(donut_ids)}, недоступны для сообщений: {len(UNREACHABLE)}")

    duration = round(time.time() - start_time, 2)

    log(f"⏱ Время работы: {duration} сек")
    log("🏁 Завершение работы")


if __name__ == "__main__":
    main()
