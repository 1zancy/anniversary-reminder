"""礼物推荐评分引擎。

评分规则：
- 关系匹配：+40
- 每命中一个兴趣：+20
- 价格区间与预算有交集：+30
- 随机扰动：0～5 分
已购买、已赠送的礼物会在调用前被排除。
"""

import random

RELATION_SCORE = 40
INTEREST_SCORE = 20
PRICE_SCORE = 30


def split_tags(raw):
    """将逗号分隔的字段拆成去重后的列表，兼容中文逗号。"""
    if not raw:
        return []
    text = str(raw).replace("，", ",")
    result = []
    seen = set()
    for item in text.split(","):
        value = item.strip()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _price_overlap(gift, budget_min, budget_max):
    return gift["price_min"] <= budget_max and gift["price_max"] >= budget_min


def score_gift(gift, relation, interests, budget_min, budget_max, rng=None):
    """对单个礼物评分并返回得分、命中项和推荐理由。"""
    rng = rng or random
    gift_relations = split_tags(gift["relations"])
    gift_interests = split_tags(gift["interests"])

    score = 0.0
    reasons = []
    relation_matched = False

    if relation and relation.casefold() in {item.casefold() for item in gift_relations}:
        score += RELATION_SCORE
        relation_matched = True
        reasons.append(f"关系匹配：{relation}")

    matched_interests = []
    gift_interest_keys = {item.casefold() for item in gift_interests}
    for interest in interests:
        if interest.casefold() in gift_interest_keys:
            score += INTEREST_SCORE
            matched_interests.append(interest)
            reasons.append(f"兴趣命中：{interest}")

    price_matched = _price_overlap(gift, budget_min, budget_max)
    if price_matched:
        score += PRICE_SCORE
        reasons.append("价格在预算内")

    random_bonus = rng.uniform(0, 5)
    score += random_bonus

    if not reasons:
        reasons.append("暂无命中，作为随机惊喜推荐")

    return {
        "score": round(score, 1),
        "score_raw": score,
        "random_bonus": round(random_bonus, 1),
        "relation_matched": relation_matched,
        "matched_interests": matched_interests,
        "price_matched": price_matched,
        "reasons": reasons,
    }


def recommend_gifts(gifts, event, excluded_gift_ids=None, limit=5, rng=None):
    """按得分降序返回前 limit 个礼物，不足时如实返回较少条目。"""
    excluded_gift_ids = excluded_gift_ids or set()
    relation = (event["relation"] or "").strip()
    interests = split_tags(event["interests"])
    budget_min = int(event["budget_min"])
    budget_max = int(event["budget_max"])
    rng = rng or random

    results = []
    for gift in gifts:
        if gift["id"] in excluded_gift_ids:
            continue
        detail = score_gift(
            gift,
            relation,
            interests,
            budget_min,
            budget_max,
            rng=rng,
        )
        item = dict(gift)
        item.update(detail)
        results.append(item)

    results.sort(key=lambda item: (-item["score_raw"], item["id"]))
    return results[:limit]
