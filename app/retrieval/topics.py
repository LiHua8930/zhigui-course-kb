"""课程知识点匹配，原物理库额外支持场景消歧。"""
import json
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .. import database as db


def match_score(question: str, point) -> int:
    q = question.casefold()
    name = (point['name'] or '').strip().casefold()
    if name and name in q:
        return 2
    keywords = db.load_json_field(point['keywords'], [])
    return int(any(k.strip() and k.strip().casefold() in q for k in keywords if isinstance(k, str)))


def focus(question: str) -> list[str]:
    rows = db.query_all(
        'SELECT DISTINCT k.name, k.keywords FROM knowledge_points k '
        'JOIN kp_paragraph_map m ON m.kp_id=k.id '
        'JOIN paragraphs p ON p.id=m.paragraph_id WHERE COALESCE(p.is_formula, 0)=0'
    )
    if not rows:
        return []
    if db.current_course_id() == 'physics':
        available = {r['name'] for r in rows}
        return [name for name in _physics_focus(question) if name in available]
    matches = [(match_score(question, r), r['name']) for r in rows]
    matches.sort(key=lambda item: (item[0], len(item[1])), reverse=True)
    return list(dict.fromkeys(name for score, name in matches if score))


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[—–−－]", "-", text).replace("图象", "图像")
    return re.sub(r"\s+", "", text)


@lru_cache(maxsize=1)
def _vocabulary():
    path = Path(__file__).resolve().parents[2] / "data/seed/knowledge_points.json"
    names = {}
    aliases = defaultdict(set)
    for point in json.loads(path.read_text(encoding="utf-8")):
        name = point["name"]
        names[_normalize(name)] = name
        for word in point["keywords"]:
            aliases[_normalize(word)].add(name)
        formula = _normalize(point["formula"]).replace("^", "")
        if "=" in formula and not re.search(r"\d[.]|,|<", formula):
            aliases[formula].add(name)
    # 共享关键词不能直接定位到某一专题；单字“功”“力”另作边界判断。
    skip = {"实验", "质量", "方向", "分解", "适用条件", "适用范围", "比例关系", "局限性",
            "斜率", "正负号", "摩擦力", "万有引力", "速度方向", "运动状态", "误差", "动力学", "SI"}
    words = {word: next(iter(values)) for word, values in aliases.items()
             if len(values) == 1 and word not in skip}
    words.update({
        "平均加速度": "加速度", "速度公式": "速度与时间的关系式", "位移公式": "位移与时间的关系式",
        "机械能守恒": "机械能守恒定律", "万有引力": "万有引力定律", "平抛": "平抛运动",
        "斜抛": "斜抛运动", "匀变速": "匀变速直线运动", "惯性定律": "牛顿第一定律",
        "x-t": "位移—时间图像", "v-t": "速度—时间图像", "速度变化率": "加速度",
        "动摩擦因数": "滑动摩擦力", "静摩擦": "静摩擦力", "滑动摩擦": "滑动摩擦力",
        "做功": "功", "做的功": "功", "F=ma": "牛顿第二定律的表达式",
        "a=Δv/Δt": "加速度", "v=Δx/Δt": "速度", "v=gt": "自由落体运动的规律",
    })
    words.update(names)
    pattern = re.compile("|".join(re.escape(w) for w in sorted(words, key=len, reverse=True) if len(w) > 1))
    return names, words, pattern


def _mentions(text: str):
    _, words, pattern = _vocabulary()
    hits = []
    for match in pattern.finditer(text):
        word = match.group()
        if word == "动能" and re.match("否|不能|够|力|源", text[match.end():]):
            continue
        if word == "合力" and text[:match.start()].endswith(("结", "综", "配")):
            continue
        hits.append((match.start(), match.end(), words[word]))
    for match in re.finditer(r"(?:^|什么是|什么叫|比较|区分|对比|求|计算|的|和|与|、)([功力])(?=$|[?。,、和与是指]|的|如何|怎么|多少|多大)", text):
        if not any(start <= match.start(1) < end for start, end, _ in hits):
            hits.append((match.start(1), match.end(1), match.group(1)))
    return sorted(hits)


def _scene(q: str, target: str) -> str | None:
    def has(pattern):
        return re.search(pattern, q) is not None

    def asks(pattern):
        return re.search(pattern, target) is not None

    if has(r"(?<![a-zA-Z])SI(?![a-zA-Z])") and not has("基本单位|导出单位"):
        return "国际单位制"
    if has("基本单位") and not has("导出单位"):
        return "基本单位"
    if has("伽利略"):
        return "伽利略理想斜面实验" if has("理想|惯性|阻力") else "伽利略对自由落体运动的研究"
    if has("参考系|参照物") and has("选取|选择|怎么选|如何选"):
        return "参考系的选取原则"
    if has("机械能") and has("验证|实验|纸带"):
        if has("误差|偏[大小]|实测|小于|略小|数据处理"):
            return "数据处理与误差分析"
        return "实验操作与注意事项" if has("操作|注意|步骤|器材|选用") else "实验原理"
    if has("纸带|计数点|打点计时器"):
        if has("误差"):
            return "实验的误差分析"
        if has("瞬时速度|点的?速度"):
            return "用纸带求瞬时速度"
        if has("频率|Hz|间隔|多久|电源|打点周期"):
            return "打点计时器"
    if has("x-t|位移-?时间图像"):
        return "位移—时间图像"
    if has("v-t|速度-?时间图像|图像法"):
        if has("拟合|图像法|描点") and has("加速度|斜率"):
            return "图像法求加速度"
        if has("斜率|加速度"):
            return "从v-t图像看加速度"
        if has("推导") and has("位移"):
            return "位移公式的推导"
        return "匀变速直线运动的v-t图像" if has("匀变速") else "速度—时间图像"
    if has("平抛|水平.*?抛出"):
        if has("频闪|描点|描绘轨迹"):
            return "实验数据处理与轨迹描绘"
        if has("斜槽|实验装置"):
            return "实验装置与操作"
        if has("分解|分运动"):
            return "平抛运动的分解方法"
        if asks("飞行时间|落地时间|多久|规律|滞空"):
            return "平抛运动的规律"
        if asks("位移|射程|水平距离|下落高度"):
            return "平抛运动的位移"
        if asks("(?<![初加])速度|速率"):
            return "平抛运动的速度"
        return "平抛运动"
    if has("斜向[上下]抛|斜抛"):
        return "斜抛运动"
    if has("渡河|过河|静水速度|河宽.*船"):
        return "小船渡河问题"
    if has("分运动|合运动") and has("时间|独立|等时"):
        return "合运动与分运动"
    if has("曲线运动|曲线轨迹"):
        if has("切线|速度的?方向"):
            return "曲线运动的速度方向"
        if has("条件|不共线"):
            return "物体做曲线运动的条件"
        if has("变速"):
            return "曲线运动是变速运动"
    if has("向心力"):
        if has("不足|不够|甩出|脱离"):
            return "离心运动"
        if has("单独|额外|受力图|效果力|重复|多画"):
            return "向心力是效果力"
        if has("来源|提供|充当|来自"):
            return "向心力的来源"
        if has("大小|多大|多少|几倍|之比|公式|计算|求向心力"):
            return "向心力的大小"
        return "向心力"
    if has("向心加速度"):
        if has("方向|变加速|指向"):
            return "向心加速度的方向"
        return "向心加速度的大小" if has("大小|多大|多少|几倍|之比|公式|计算|求向心加速度") else "向心加速度"
    if has("同步卫星"):
        return "地球同步卫星"
    if has("第一宇宙速度|近地环绕速度"):
        return "第一宇宙速度"
    if has("卫星") and has("轨道|运行|周期|半径|速度|高度"):
        return "人造地球卫星的运行规律"
    if has("面积定律|扫过.*面积|近日点.*远日点|远日点.*近日点"):
        return "开普勒第二定律"
    if has("半长轴|行星.*公转周期"):
        return "开普勒第三定律"
    if has("椭圆轨道|行星.*焦点"):
        return "开普勒第一定律"
    if has("地球的?质量|称量地球"):
        return "称量地球的质量"
    if has("天体的?质量|中心星体质量"):
        return "计算天体的质量"
    if has("万有引力"):
        if has("适用|条件"):
            return "万有引力定律的适用条件"
        return "万有引力与重力的关系" if has("重力(?!加速度)") else "万有引力定律"
    if has("牛顿力学|经典力学") and has("光速|微观|局限|适用"):
        return "牛顿力学的局限性"
    if has("线速度|角速度") and has("皮带|齿轮|传动|同轴|转盘"):
        return "传动装置中线速度与角速度的关系"
    if has("线速度") and has("角速度"):
        return "线速度与角速度的关系"
    if has("功率"):
        if has("额定|实际功率"):
            return "额定功率与实际功率"
        return "功率与速度的关系" if has("牵引力|速度|车速|m/s") else "功率"
    if has("机械能"):
        if has("守恒") and has("条件|何时|能否|是否|什么情况"):
            return "机械能守恒的条件"
        if has("守恒"):
            return "机械能守恒定律的应用" if has("应用|求解|计算") else "机械能守恒定律"
        if has("动能|势能") and has("转化|变化|不计|忽略"):
            return "机械能守恒定律"
    if has("重力做功|重力所?做的功"):
        return "重力做功与重力势能的变化" if has("势能") else "重力做功的特点"
    if has("变力") and has("做功|功的|动能定理"):
        return "用动能定理求变力做功"
    if has("总功|合外力.*功|合力.*功"):
        return "动能定理" if has("动能|速度|速率|m/s") else "总功的计算"
    if has("正功|负功|不做功"):
        return "正功与负功"
    if asks("做功|做的功|做多少功|做了多少功"):
        return "功"
    if has("劲度系数|弹簧常量|N/m|弹簧.*伸长|弹簧.*压缩"):
        return "弹性势能" if has("势能") else "胡克定律"
    if has("平衡力") and has("相互作用|反作用|支持力|压力|作用力"):
        return "相互作用力与平衡力的区别"
    if has("平衡摩擦力|补偿阻力"):
        return "实验平衡摩擦力"
    if has("共点力.*平衡|平衡条件|才能平衡|使.*平衡|保持平衡"):
        return "共点力的平衡条件"
    if has("摩擦力") and asks("方向|朝哪|指向"):
        return "摩擦力的方向"
    if has("滑动摩擦|动摩擦因数") and has("影响因素|哪些因素|与.*有关"):
        return "影响滑动摩擦力大小的因素"
    if has("摩擦力") and has("动力|阻力"):
        return "摩擦力既可以作动力也可以作阻力"
    if has("惯性") and has("质量|惯性大小|惯性的大小"):
        return "惯性大小的量度"
    if has("突然|瞬间|瞬时性") and has("撤去|撤掉|剪断|切断|牛顿第二定律"):
        return "牛顿第二定律的瞬时性"
    if has("牛顿第二定律"):
        if has("表达式|公式"):
            return "牛顿第二定律的表达式"
        if has("适用"):
            return "牛顿第二定律的适用范围"
        if has("矢量|方向"):
            return "牛顿第二定律的矢量性"
    if has("完全失重|失重.*示数为零"):
        return "完全失重"
    if has("超重|失重|控制变量法|整体法|隔离法|牛顿第[一二三]定律|伽利略|动能定理"):
        return None
    if has("自由落体|自由下落|静止.*下落"):
        if asks("落地|多久|多少|多大|高度|规律|公式|时间|速率|(?<!加)速度"):
            return "自由落体运动的规律"
        return "自由落体加速度" if asks("加速度") else "自由落体运动"
    if has("加速度") and has("(?<![加角线初末])速度") and has("为零|一定|关系|可能|越大"):
        return "加速度与速度的关系"
    if has(r"质量|\dkg|\d千克") and has(r"合力|合外力|推力|拉力|\d(?:N(?![a-zA-Z/])|牛)") and has("加速度|m/s2"):
        return "牛顿第二定律"
    if has("追上|追及|相遇"):
        return "追及相遇问题"
    if has("匀[加减变]速|初速度|刹车|刹停|m/s2|米每二次方秒|加速度恒"):
        if has("从静止|由静止|初速度为[零0]") and has("之比|比例|第.+秒内"):
            return "初速度为零的匀加速直线运动的比例关系"
        if has("刹车距离|制动距离|不含时间|速度与位移|位移与速度|未知时间"):
            return "速度与位移的关系式"
        if asks("位移|走多远|行驶距离"):
            return "位移与时间的关系式" if has(r"时间|秒|\ds(?![a-z])") else "速度与位移的关系式"
        if asks("末速度|末速|(?<![加初平均])速度(?:多大|多少|是多少|为多少|$)"):
            return "速度与时间的关系式"
    return None


def _physics_focus(question: str) -> list[str]:
    """优先识别明确并列的概念，其次根据物理场景与所求量消歧。"""
    q = _normalize(question).strip("?。!").replace("^", "")
    if not q:
        return []
    names, _, _ = _vocabulary()
    if q in names:
        return [names[q]]
    q = re.sub(r"(牛顿|开普勒)(第[一二三]定律[和与、])(第[一二三]定律)", r"\1\2\1\3", q)
    hits = _mentions(q)
    if len(hits) > 1 and re.search("比较|区别|区分|不同|异同|分别|各是|各为|还是|差别|对比|[和与][^,。]*多少", q):
        paired = []
        for (_, end, first), (start, _, second) in zip(hits, hits[1:]):
            if re.fullmatch("和|与|及|、|还是|跟|或|以及", q[end:start]):
                paired.extend((first, second))
        if len(set(paired)) > 1 and not set(paired) <= {"正功与负功", "功"}:
            return list(dict.fromkeys(paired))
    target = re.split(r"[,。;!?]|求解?|计算|估算", q)[-1] or q
    scene = _scene(q, target)
    if scene:
        return [scene]
    if not hits:
        return []
    # 明确的求解目标优先于已知量；同一分句中优先长词。
    def rank(hit):
        start, end, name = hit
        requested = start >= len(q) - len(target) and len(target) < len(q)
        return requested, end - start, q[start:end] == _normalize(name)

    return [max(hits, key=rank)[2]]
