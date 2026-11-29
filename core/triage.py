# -*- coding: utf-8 -*-
"""视觉层：YOLOv8 玉米病虫害分流定级。

把 YOLO 类别按关键词映射到 病害/虫害/其他 三条通道（config.json vision.categories
可改关键词，大小写不敏感、中英文都认）：

- 虫害通道：按"头/图"计，对照经济阈值 pest_threshold 定级（0~3）；
- 病害通道：按分割掩码面积占比计，对照 severity.thresholds 定级（0~3）；
- 综合分级取两通道较高者，处置路由按 IPM 原则给文字建议。

纯函数，不依赖 cv2 / torch；MQTT / 剧本来源的虫情同样能分流（只是病害面积缺测）。
"""

DEFAULT_CATEGORIES = {
    'pest': ['earworm', 'borer', 'armyworm', 'aphid', 'cutworm', 'beetle', 'worm',
             'bug', 'fly', 'locust', 'thrips', 'mite',
             '虫', '蛾', '螟', '蚜', '蝗', '甲', '虱'],
    'disease': ['rust', 'blight', 'spot', 'smut', 'rot', 'mildew', 'lesion',
                'wilt', 'sheath', 'ring spot', 'leaf spot',
                '病', '锈', '斑', '霉', '腐', '枯'],
}

GRADE_KEYS = ('grade', 'label', 'basis')


def classify(name, categories=None):
    n = str(name or '').lower()
    cats = categories or {}
    for cat in ('disease', 'pest'):        # 病害关键词优先（"病"字类名更具体）
        for kw in cats.get(cat) or DEFAULT_CATEGORIES[cat]:
            if str(kw).lower() in n:
                return cat
    return 'other'


def _grade_label(grade, params):
    labels = (params.get('severity') or {}).get('grade_labels') or \
             ['0级 健康', '1级 轻度发生', '2级 中度发生', '3级 重度发生']
    return labels[min(max(0, int(grade)), len(labels) - 1)]


def _grade_pest(count, threshold):
    """虫害按虫口数对照经济阈值（与 decision.grade_of 的虫口口径一致）。"""
    if not count:
        return 0
    if threshold and count >= threshold * 2:
        return 3
    if threshold and count >= threshold:
        return 2
    return 1


def _grade_disease(count, area_pct, thresholds):
    """病害按分割面积占比（与 decision.grade_of 的面积口径一致）。"""
    t1 = float(thresholds[0]) if thresholds else 5.0
    t2 = float(thresholds[1]) if len(thresholds) > 1 else 15.0
    if (not count) and (area_pct is None or area_pct < 0.5):
        return 0
    if area_pct is None:
        return 1 if count else 0        # 有病斑检出但掩码缺测：至少记轻度
    if area_pct < t1:
        return 1
    if area_pct < t2:
        return 2
    return 3


def triage(per_class, per_class_area, count, threshold, params, categories=None):
    """分流定级主入口。

    per_class       : {类名: 头数}
    per_class_area  : {类名: 面积占比%}（分割模型才有；缺测传 {}）
    count           : 总虫量（头/图）
    threshold       : 经济阈值（头/图）
    params          : config.params（用 severity / grade_labels）
    返回可直接进 build_state 的字典。
    """
    buckets = {'pest': {}, 'disease': {}, 'other': {}}
    for label, n in (per_class or {}).items():
        buckets[classify(label, categories)][label] = n

    area_by_cat = {'pest': 0.0, 'disease': 0.0, 'other': 0.0}
    for label, pct in (per_class_area or {}).items():
        cat = classify(label, categories)
        area_by_cat[cat] += float(pct or 0.0)

    pest_count = sum(buckets['pest'].values())
    disease_count = sum(buckets['disease'].values())
    other_count = sum(buckets['other'].values())

    thresholds = (params.get('severity') or {}).get('thresholds') or [5, 15]

    g_pest = _grade_pest(pest_count, threshold)
    g_dis = _grade_disease(disease_count, area_by_cat['disease'] or None, thresholds)
    g_overall = max(g_pest, g_dis)

    routes = []
    if g_dis >= 2:
        routes.append('病害通道 %s：按 IPM 原则化学防治介入，喷药前确认 6 小时雨窗与安全间隔'
                      % _grade_label(g_dis, params))
    elif g_dis == 1:
        routes.append('病害通道 %s：摘除病叶带出田块销毁，加密监测，暂不化学防治'
                      % _grade_label(g_dis, params))
    if g_pest >= 2:
        routes.append('虫害通道 %s：虫量已超经济阈值，按净收益最优方案处置'
                      % _grade_label(g_pest, params))
    elif g_pest == 1:
        routes.append('虫害通道 %s：优先物理诱杀（杀虫灯/黄板），免化学农药'
                      % _grade_label(g_pest, params))
    if not routes:
        routes.append('两通道均未达处置线：0 级健康，按监测周期继续观察')

    return {
        'pest': {'count': pest_count, 'classes': buckets['pest'],
                 'area_pct': round(area_by_cat['pest'], 2), 'grade': g_pest,
                 'label': _grade_label(g_pest, params)},
        'disease': {'count': disease_count, 'classes': buckets['disease'],
                    'area_pct': round(area_by_cat['disease'], 2), 'grade': g_dis,
                    'label': _grade_label(g_dis, params)},
        'other': {'count': other_count, 'classes': buckets['other'],
                  'area_pct': round(area_by_cat['other'], 2)},
        'overall': {'grade': g_overall, 'label': _grade_label(g_overall, params)},
        'routes': routes,
        'counts': {'pest': pest_count, 'disease': disease_count,
                   'other': other_count, 'total': float(count or 0)},
    }
