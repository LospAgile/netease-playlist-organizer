# -*- coding: utf-8 -*-
"""音乐歌手风格、精细语种（国/粤/英/日/韩/闽南/法/西/无歌词等）与情绪氛围知识库。"""
from __future__ import annotations

import re

# ---------- 合法枚举集合（用于 LLM 返回值强校验，防止前端筛选器分裂） ----------
VALID_LANGUAGES = (
    "国语", "英语", "粤语", "韩语", "日语", "闽南语", "法语", "西班牙语", "泰语", "无歌词", "其他外语"
)
VALID_MOODS = ("活泼轻快", "抒情治愈", "松弛慵懒", "深情伤感", "燃向提神")
VALID_GENRES = (
    "流行", "民谣与独立", "R&B与律动", "摇滚与乐队", "乡村与原声",
    "舞曲与K-Pop", "爵士与拉丁香颂", "古风与国风", "纯音乐与器乐"
)

# 常见 LLM 同义词规范化映射
LANGUAGE_ALIASES = {
    "中文": "国语", "华语": "国语", "普通话": "国语", "Mandarin": "国语",
    "英文": "英语", "English": "英语",
    "广东话": "粤语", "Cantonese": "粤语",
    "台语": "闽南语", "河洛语": "闽南语",
    "韩文": "韩语", "日文": "日语", "西语": "西班牙语",
    "纯音乐": "无歌词", "器乐": "无歌词", "Instrumental": "无歌词",
}

# ---------- 粤语识别 ----------
CANTONESE_LYRIC_CHARS = re.compile(r"[嘅喺咗佢唔咁乜嘢睇搵冇嚟啲㗎咩噃係]")
CANTONESE_LYRIC_PHRASES = re.compile(
    r"(点解|边个|依家|而家|咁样|唔好|唔会|唔知|唔系|唔想|唔使|乜嘢|几多|几时|靓女|拍拖|挂住|返去|翻去|讲不出|无谓|心淡)"
)
CANTONESE_LYRICIST_RE = re.compile(
    r"(黄伟文|黃偉文|林若宁|林若寧|陈咏谦|陳詠謙|潘伟源|潘偉源|潘源良|郑国江|鄭國江|向雪怀|向雪懷|林振强|林振強|刘卓辉|劉卓輝|陈少琪|陳少琪|阮世生|冯曦妤|馮曦妤|小美|李峻一|夏至|颉臣|頡臣|简宁|簡寧|梁伟文|梁偉文|林海峰|徐继宗|徐繼宗|邝兆昌|鄺兆昌|方杰|于逸尧|於逸堯|李克勤|李明声|黎彼得|卢国沾|盧國沾|甄健强|甄健強|梁栢坚|梁栢堅|小克|钟说|鍾說)"
)
MANDARIN_LYRICIST_RE = re.compile(
    r"(易家扬|易家揚|何启弘|何啟弘|姚若龙|姚若龍|姚谦|姚謙|许常德|許常德|李焯雄|李宗盛|小寒|葛大为|葛大為|小柯|汪苏泷|李荣浩|徐世珍|庄奴|王海涛|陈乐融|陈耀川|廖莹如|梁文福|木兰号|陈韦伶|火星电台|林怡凤|黄婷|崔惟楷|王裕宗|李安修|杨明学|蔡健雅|周杰伦|方文山|赵照|孙艺|刘志宏|刘得勋|陈蝶衣)"
)

HK_ARTISTS = {
    "陈奕迅", "张学友", "古巨基", "杨千嬅", "林忆莲", "陈小春", "陈慧琳", "李克勤",
    "张敬轩", "谢安琪", "郑中基", "谭咏麟", "草蜢", "郑秀文", "王菲", "莫文蔚",
    "容祖儿", "Twins", "Beyond", "张国荣", "梅艳芳", "陈百强", "林子祥", "徐小凤",
    "许冠杰", "周慧敏", "黎明", "郭富城", "刘德华", "AGA", "卫兰", "薛凯琪",
    "侧田", "麦浚龙", "林家谦", "MC 张天赋", "Dear Jane", "RubberBand", "陈柏宇",
    "周柏豪", "连诗雅", "吴雨霏", "卢巧音", "许志安", "苏永康", "梁汉文", "梁咏琪",
    "郑伊健", "陈慧娴", "关淑怡", "叶倩文", "林峯", "钟嘉欣", "谢霆锋", "Gareth.T",
    "方大同", "邓丽欣", "傅颖", "泳儿", "洪卓立", "周国贤", "C AllStar", "陈蕾",
    "Serrini", "林海峰", "达明一派", "太极", "温拿", "许廷铿", "胡鸿钧", "菊梓乔",
    "Gin Lee", "李幸倪", "张智霖", "何韵诗", "黄耀明", "王菀之", "蓝奕邦", "官恩娜",
    "关心妍", "陈晓东", "彭羚", "汤宝如", "黎瑞恩", "郑融", "方力申", "小肥",
    "Supper Moment", "林欣彤", "吴若希", "JW 王灏儿", "曾比特", "G.E.M.邓紫棋",
    "卢冠廷", "吕方", "关正杰", "罗文", "甄妮", "刘小慧", "王馨平", "杨采妮",
    "張子铭", "丁家怡", "黄贯中", "黄家驹", "邝美云", "周华健", "林奕匡", "陈苑淇"
}

PURE_CANTONESE_ARTISTS = {
    "杨千嬅", "李克勤", "张敬轩", "谢安琪", "谭咏麟", "草蜢", "郑秀文", "陈慧娴",
    "关淑怡", "卫兰", "AGA", "邓丽欣", "周柏豪", "陈百强", "Beyond", "张国荣",
    "梅艳芳", "林子祥", "徐小凤", "许冠杰", "容祖儿", "Twins", "侧田", "麦浚龙",
    "林家谦", "MC 张天赋", "Dear Jane", "陈柏宇", "连诗雅", "吴雨霏", "卢巧音",
    "许志安", "梁汉文", "郑伊健", "林峯", "钟嘉欣", "Gareth.T", "泳儿", "洪卓立",
    "周国贤", "陈蕾", "王菀之", "何韵诗", "黄耀明", "官恩娜", "关心妍", "汤宝如",
    "黎瑞恩", "方力申", "卢冠廷", "吕方", "关正杰", "罗文", "甄妮", "張子铭", "丁家怡",
    "林奕匡", "陈苑淇"
}

CANTONESE_TITLE_RE = re.compile(
    r"(粤语|\(粤\)|廣東|富士山下|浮夸|K歌之王|单车|夕阳无限好|最佳损友|葡萄成熟时|倾城|红日|护花使者|月半小夜曲|喜帖街|囍帖街|钟无艳|小城大事|可惜我是水瓶座|少女的祈祷|再见二丁目|处处吻|野孩子|终身美丽|默契|煞科|爱与诚|爱得太迟|必杀技|劲歌金曲|千千阙歌|飘雪|人生何处不相逢|海阔天空|光辉岁月|喜欢你|真的爱你|情人|冷雨夜|不再犹豫|一生何求|偏偏喜欢你|涟漪|分分钟需要你|男儿当自强|敢爱敢做|千亿个夜晚|一生中最爱|水中花|讲不出再见|爱在深秋|雾之恋|半梦半醒|忘情森巴舞|遥远的她|每天爱你多一些|只想一生跟你走|李香兰|饿狼传说|头发乱了|爱是永恒|暗涌|暧昧|偿还|执迷不悔|冷战|爱与痛的边缘|约定|邮差|给自己的情书|无赖|闭目入神|相依为命|献世|犯贱|乱世巨星|七友|酷爱|樱花树下|春秋|青春常驻|百年树木|骚灵情歌|罗生门|耿耿于怀|念念不忘|陀飞轮|苦瓜|一丝不挂|无人之境|沙龙|于心有愧|七百年后|人来人往|明年今日|Shall We Talk|打回原形|大开眼戒|落花流水|不如不见|黑择明|白玫瑰|裙下之臣|时代巨轮|岁月如歌|十面埋伏|防不胜防|绵绵|天下无双|与我常在|我的快乐时代|黄金时代|幸福摩天轮|每一个明天|今日|阿牛|阿士匹灵|低等动物|活着多好|孤儿仔|热岛小夜曲|花花宇宙|大日子|失忆周末|谁愿放手|前所未见|阁楼|临走前吻我|电灯胆|好好恋爱|他不准我哭|好心分手|三角志|垃圾|绝|奇洛李维斯的回信|给十年后的我|男孩像你|小玩意|灰色|倾斜|野花|依然|滴汗|假如让你吻下去|心野夜|再见悲哀|大哥|就算世界无童话|离家出走|心乱如麻|杂技|街灯晚餐|验伤|唯独你是不可取替|烂泥|男人最痛|越吻越伤心|老派约会之必要|银河修理员|神奇的糊涂魔药|一人之境|记忆棉|漫步人生路|上海滩|铁血丹心|世间始终你好|万水千山总是情|旧情绵绵|分手总要在雨天|蓝雨|太阳星辰|情已逝|丝丝记忆|月半弯|还是觉得你最好|爱火花|真情流露|怎么舍得你|你的名字我的姓氏|不老的传说|这么近那么远|有个人|天下太平|碌卡|我们万岁|任我行|时光倒流二十年|今天只做一件事|重口味|重头开始|不来也不去|难得有情人|我的亲爱|半点心|弥敦道|初初|灰姑娘|南瓜车|勇|我是羊|自由行|稀客|只谈风月不谈恋爱|到此为止|男左女右|合久必婚|宏愿|够钟|人非草木|你瞒我瞒|相爱很难|17岁|失恋|高山低谷|不能成情人|恋爱为何物|天空没有极限|想听)"
)

# ---------- 纯音乐 / 器乐精准识别 ----------
INSTRUMENTAL_ARTISTS = {
    "Yiruma", "李闰珉", "Johann Pachelbel", "Pachelbel", "久石让", "Joe Hisaishi",
    "坂本龙一", "Ryuichi Sakamoto", "Richard Clayderman", "理查德·克莱德曼",
    "Bandari", "班得瑞", "Ludovico Einaudi", "Max Richter", "Yanni", "雅尼",
    "Secret Garden", "神秘园", "Kenny G", "押尾光太郎", "押尾コータロー", "岸部真明",
    "DEPAPEPE", "V.K克", "林海", "文武贝", "陈致逸", "HOYO-MiX", "Thomas Bergersen",
    "Two Steps From Hell", "Hans Zimmer", "Kevin Kern", "George Winston", "Brian Crain",
    "David Nevue", "The Piano Guys", "2CELLOS", "Lindsey Stirling", "Maksim", "马克西姆",
    "Ayasa", "宗次郎", "喜多郎", "神思者", "DJ OKAWARI", "Nujabes", "石进", "昼夜",
    "Chopin", "Beethoven", "Mozart", "Bach", "Debussy", "Tchaikovsky", "Vivaldi",
    "Brian Tyler", "Ramin Djawadi", "Howard Shore", "John Williams", "Ennio Morricone"
}
INSTRUMENTAL_ARTISTS_LOWER = {a.lower() for a in INSTRUMENTAL_ARTISTS}

INSTRUMENTAL_TITLE_RE = re.compile(
    r"(纯音乐|Instrumental|River Flows in You|Kiss the Rain|Canon in D|\bPachelbel\b|卡农|梦中的婚礼|秋日私语|克罗地亚狂想曲|夜的钢琴曲|Merry Christmas Mr\.?\s*Lawrence|Sonata|Nocturne|Prelude|Symphony|Concerto|Etude|Waltz in|Op\.\s*\d+|BWV\s*\d+|Piano Solo|Guitar Solo|伴奏版|钢琴版)",
    re.I,
)

# ---------- 闽南语 / 台语识别（去除会误伤经典国语歌的宽泛词） ----------
MINNAN_TITLE_RE = re.compile(
    r"(闽南语|台语版|蚵仔面线|志明与春娇|憨人|垃圾车|轧车|心中无别人|出头天|浪子回头|浪流连|爱情你比我想的阁较伟大|世界第一等|爱拼才会赢|家后|追追追|欢喜就好|酒后的心声|鼓声若响|向前走|树枝孤鸟|煞到你|鱼仔|明仔载|无眠|你啊你啊|雨夜花|思慕的人|海海人生|人生的歌)"
)

# 使用英文/拼音艺名的华语歌手（避免纯数字/英文歌名时被误判进欧美外语）
CHINESE_ENGLISH_NAME_ARTISTS = {
    "TizzyT", "Tizzy T", "GAI", "MC HotDog", "Jony J", "Capper", "KnowKnow", "Ty.",
    "ØZI", "Karencici", "9m88", "AGA", "Gareth.T", "BY2", "By2", "S.H.E", "Jam",
    "Higher Brothers", "Masiwei", "Psy.P", "Melo", "DZKnow", "VAVA", "VaVa", "Vinida",
    "Lexie Liu", "C-BLOCK", "Dough-Boy", "Step.jad", "J.Sheon", "Namewee", "Bii",
    "OSN", "Marz23", "Kafe.Hu", "AR", "Boi!", "PACT", "AIR", "Tia Ray", "TIA RAY",
    "G.E.M.", "JJ Lin", "Jay Chou", "Eason Chan", "Khalil Fong", "David Tao",
    "K.D", "F.I.R.", "A-Lin", "LBI利比", "en", "Zyboy忠宇"
}
CHINESE_ENGLISH_NAME_LOWER = {a.lower() for a in CHINESE_ENGLISH_NAME_ARTISTS}

# ---------- 法语 / 西班牙语 / 泰语 ----------
# 仅收录主要输出法语的艺人（Céline Dion 等大量英文歌的双语艺人改由歌词/法语标题判定）
FRENCH_ARTISTS = {
    "Thomas Fersen", "Joe Dassin", "Stromae", "Indila", "Zaz",
    "Joyce Jonathan", "Alizée", "Édith Piaf", "Mylène Farmer",
    "Angèle", "Pomme", "Louane", "Yann Tiersen", "Keren Ann", "Clémentine",
    "Camille", "Coralie Clément", "Benjamin Biolay", "Hélène"
}
FRENCH_ARTISTS_LOWER = {a.lower() for a in FRENCH_ARTISTS}
FRENCH_TITLE_RE = re.compile(
    r"(Champs-Élysées|Je t'aime|La Vie En Rose|Sous le ciel|Non, je ne|L'amour|C'est|Félix|\bPour\b|\bAvec\b|\bDans\b|\bMon\b|\bMa\b|\bMes\b|\bLes\b|\bDes\b|\bUne\b)",
    re.I,
)

# 仅收录主要输出西语的艺人（Shakira / Camila Cabello 等大量英文歌艺人改由歌词/西语标题判定）
SPANISH_ARTISTS = {
    "Álvaro Soler", "Sebastián Yatra", "Luis Fonsi", "Enrique Iglesias",
    "Maluma", "J Balvin", "Bad Bunny", "Daddy Yankee", "Ricky Martin", "Marc Anthony",
    "Rosalía", "Morat", "Jesse & Joy", "Reik", "Camilo", "Karol G", "Becky G",
    "Gipsy Kings", "Julio Iglesias", "Juanes", "Nicky Jam", "Ozuna"
}
SPANISH_ARTISTS_LOWER = {a.lower() for a in SPANISH_ARTISTS}
SPANISH_TITLE_RE = re.compile(
    r"(ñ|¡|¿|\bEl Camino\b|\bSofia\b|\bLa Cintura\b|\bUn Año\b|\bDespacito\b|\bCorazón\b|\bAmor\b|\bBaila\b|\bVivir\b|\bContigo\b|\bMañana\b|\bSin Ti\b|\bLa Bicicleta\b|\bChantaje\b)",
    re.I,
)

THAI_RE = re.compile(r"[\u0e00-\u0e7f]")

# ---------- 韩语 ----------
KPOP_UPBEAT_ARTISTS = {
    "TWICE", "Apink", "T-ara", "T-ARA", "MOMOLAND", "BESTie", "BLACKPINK", "BTS",
    "EXO", "BIGBANG", "G-DRAGON", "GD", "权志龙", "TAEYANG", "太阳", "少女时代",
    "Girls' Generation", "Red Velvet", "GFRIEND", "MAMAMOO", "OH MY GIRL", "ITZY",
    "aespa", "NewJeans", "IVE", "LE SSERAFIM", "(G)I-DLE", "PSY", "Super Junior",
    "2NE1", "Wonder Girls", "KARA", "SISTAR", "AOA", "EXID", "miss A", "f(x)",
    "4Minute", "SHINee", "CNBLUE", "FTISLAND", "DAY6", "SEVENTEEN", "NCT", "WINNER",
    "iKON", "ZICO", "朴宰范", "Jay Park", "宣美", "SUNMI", "泫雅", "HyunA", "请夏",
    "CHUNG HA", "华莎", "JENNIE", "LISA", "ROSÉ", "JISOO", "S.E.S.", "Fin.K.L",
    "Brown Eyed Girls", "After School", "Orange Caramel", "Nine Muses", "Lovelyz",
    "WJSN", "fromis_9", "IZ*ONE", "STAYC", "FIFTY FIFTY", "ILLIT", "BABYMONSTER",
    "NMIXX", "Girl's Day", "Secret", "Rainbow", "Crayon Pop", "Loco", "Crush",
    "Zion.T", "DEAN", "Rain", "BoA", "东方神起", "2PM", "B1A4", "INFINITE",
    "BEAST", "Highlight", "GOT7", "MONSTA X", "Stray Kids", "TXT", "ENHYPEN"
}
KPOP_UPBEAT_LOWER = {a.lower() for a in KPOP_UPBEAT_ARTISTS}

KR_BALLAD_ARTISTS = {
    "Sunny Hill", "SS501", "Krystal", "IU", "李知恩", "太妍", "TAEYEON", "泰妍",
    "金泰妍", "白智英", "Gummy", "Lyn", "Davichi", "Heize", "Punch", "CHEN",
    "伯贤", "BAEKHYUN", "Ailee", "Bol4", "脸红的思春期", "볼빨간사춘기", "10cm",
    "10CM", "AKMU", "乐童音乐家", "Standing Egg", "Acourve", "J.Rabbit", "Urban Zakapa",
    "Roy Kim", "Eddy Kim", "Paul Kim", "郑承焕", "朴孝信", "成始璄", "张凡俊",
    "Busker Busker", "李遐怡", "LEE HI", "白艺潾", "Yerin Baek", "Sondia", "K.Will",
    "SG Wannabe", "2AM", "金娜英", "Ben", "MeloMance", "J_ust", "JANNABI", "잔나비",
    "权珍雅", "郑恩地"
}
KR_BALLAD_LOWER = {a.lower() for a in KR_BALLAD_ARTISTS}

# ---------- 日语 ----------
JP_ARTISTS = {
    "つじあやの", "辻亚弥乃", "YOASOBI", "米津玄师", "宇多田光", "宇多田ヒカル",
    "中岛美嘉", "中島美嘉", "中岛美雪", "滨崎步", "安室奈美惠", "仓木麻衣", "坂井泉水",
    "ZARD", "Aimer", "LiSA", "RADWIMPS", "Official髭男dism", "King Gnu", "藤井风",
    "藤井 風", "Vaundy", "优里", "あいみょん", "爱缪", "Aimyon", "ヨルシカ", "Yorushika",
    "ずっと真夜中でいいのに。", "ZUTOMAYO", "Ado", "Eve", "Mrs. GREEN APPLE", "back number",
    "ONE OK ROCK", "SEKAI NO OWARI", "岚", "ARASHI", "SMAP", "平井坚", "福山雅治",
    "小田和正", "桑田佳祐", "玉置浩二", "安全地带", "德永英明", "谷村新司",
    "泽野弘之", "椎名林檎", "东京事变", "大冢爱", "西野加奈", "手嶌葵",
    "夏川里美", "Kiroro", "生物股长", "柚子", "可苦可乐", "Mr.Children", "Spitz",
    "BUMP OF CHICKEN", "中森明菜", "松田圣子", "山口百惠", "竹内玛莉亚", "山下达郎",
    "小野丽莎", "Lisa Ono", "花泽香菜", "初音ミク", "鹿乃", "锁那", "milet",
    "星野源", "秦基博", "平井大", "清水翔太", "JUJU", "MISIA", "YUI", "miwa",
    "向井太一", "森山直太朗", "岡崎律子", "BEGIN", "木村弓", "ビッケブランカ",
    "伊藤サチコ", "majiko", "このきち", "火西肆"
}
JP_ARTISTS_LOWER = {a.lower() for a in JP_ARTISTS}

# ---------- 风格池 ----------
FOLK_INDIE_ARTISTS = {
    "陈绮贞", "毛不易", "Jam", "赵雷", "花粥", "陈粒", "房东的猫", "阿肆", "魏如萱",
    "卢广仲", "孟慧圆", "万玲琳", "谢春花", "焦迈奇", "老狼", "张悬", "安溥", "陈鸿宇",
    "夏小虎", "朴树", "李健", "齐一", "曾轶可", "刘昊霖", "愚青", "陈婧霏", "风子",
    "晓月老板", "李上安", "孟凡明", "许飞", "刘瑞琦", "沈以诚", "徐秉龙", "简弘亦",
    "金玟岐", "以冬", "伦桑", "锦零", "冯沁苑(买辣椒也用券)", "龚子婕JessieG",
    "牛奶咖啡", "好妹妹", "宋冬野", "马頔", "尧十三", "李志", "丢火车", "鹿先森乐队",
    "安来宁", "程璧", "莫西子诗", "周云蓬", "小娟&山谷里的居民", "自然卷", "林一峰",
    "岑宁儿", "洪安妮", "白安", "任素汐", "胡德夫", "罗大佑", "李宗盛", "万芳",
    "齐豫", "陈升", "水木年华", "叶蓓", "高晓松", "筠子", "斯斯与帆", "厨子和戏子",
    "隔壁老樊", "郭旭", "柳爽", "贰佰", "礼越", "琳谊 Ring", "雷光夏", "王若琳",
    "陈雪凝", "枯木逢春", "暗杠", "寅子", "买辣椒也用券", "银临", "河图", "音频怪物",
    "双笙（陈元汐）", "等什么君(邓寓君)", "排骨教主", "西瓜JUN", "KBShinya", "三无MarBlue",
    "曹方", "张玮玮", "郭龙", "邵夷贝", "彭坦", "春晓", "洪启", "低苦艾", "钟立风",
    "川子", "郝云", "大冰", "贰婶", "蔡琴", "孟庭苇", "齐秦", "小霞", "黄龄", "袁泉",
    "戴佩妮", "徐佳莹", "蔡健雅", "陈珊妮", "杨乃文", "许哲珮", "王汇筑", "柯智棠",
    "郑宜农", "甜梅号", "雷擎", "洪佩瑜", "脆乐团", "Crispy脆乐团", "好乐团 GoodBand",
    "理想混蛋", "南西肯恩", "守夜人", "Cicada", "王贰浪", "王北车", "曲婉婷", "阿兰",
    "魏诗莹", "陈睿怡", "李雪莱", "范倪Liu", "yihuik苡慧", "很美味", "徐化文（四熹丸子）",
    "刘大壮", "杜宣达", "王唯旖", "林韵乔", "鹏泊", "夏天Alex", "倪健", "王胜", "许一鸣",
    "RAiNBOW计划", "回音哥", "李霄云", "囍浪"
}

ROCK_BAND_ARTISTS = {
    "五月天", "五月天 阿信", "张震岳", "苏打绿", "鱼丁糸", "Fine乐团", "告五人",
    "夏日入侵企画", "棱镜乐队", "动力火车", "伍佰", "伍佰 & China Blue", "黑豹乐队",
    "郑钧", "痛仰乐队", "旅行团乐队", "回春丹", "康姆士COM'Z", "落日飞车",
    "椅子乐团 The Chairs", "八三夭", "木马Muma", "梁博", "信乐团", "苏见信",
    "逃跑计划", "新裤子", "刺猬", "五条人", "达达乐队", "草东没有派对", "茄子蛋",
    "麋先生", "老王乐队", "美秀集团", "甜约翰", "傻子与白痴", "deca joins",
    "TRASH", "F.I.R.", "飞儿乐团", "花儿乐队", "大张伟", "唐朝乐队", "窦唯",
    "崔健", "许巍", "汪峰", "零点乐队", "二手玫瑰", "重塑雕像的权利", "盘尼西林",
    "Mandarin", "Click#15", "橘子海", "声音碎片", "声音玩具", "海朋森", "法兹乐队",
    "福禄寿FloruitShow", "霓虹花园", "银河快递", "脆莓", "和平饭店", "帆布小镇",
    "万能青年旅店", "萧敬腾", "狮子LION", "Beyond",
    "Maroon 5", "Imagine Dragons", "AJR", "Mando Diao", "Bob Seger", "Avril Lavigne",
    "Coldplay", "Linkin Park", "OneRepublic", "Green Day", "Oasis", "Queen", "AC/DC",
    "Bon Jovi", "Eagles", "The Beatles", "Radiohead", "Muse", "The Killers",
    "Arctic Monkeys", "Foo Fighters", "Nirvana", "Guns N' Roses", "Aerosmith",
    "Michael Learns To Rock", "A Rocket to the Moon", "Before You Exit", "Kingsfoil",
    "The Heart Strings", "Neo Retros", "The Silent League", "Fun.", "Fall Out Boy",
    "Panic! At The Disco", "Twenty One Pilots", "Paramore", "Alice Merton"
}
ROCK_BAND_LOWER = {a.lower() for a in ROCK_BAND_ARTISTS}

RNB_GROOVE_ARTISTS = {
    "陶喆", "方大同", "王力宏", "潘玮柏", "袁娅维TIA RAY", "余佳运", "郭顶",
    "李玖哲", "曹格", "吴克群", "苏醒", "孙盛希", "周汤豪", "满舒克", "7JZ",
    "热狗", "MC HotDog", "顽童MJ116", "瘦子E.SO", "蛋堡", "国蛋", "Jony J",
    "GAI周延", "GAI", "艾热", "法老", "马思唯", "Masiwei", "Higher Brothers",
    "谢帝", "王以太", "派克特", "Tizzy T", "TizzyT", "乃万", "姜云升", "沙一汀",
    "Capper", "KEY.L刘聪", "盛宇", "小鬼-王琳凯", "KnowKnow", "Ty.", "ØZI",
    "高尔宣", "9m88", "Julia Wu 吴卓源", "Karencici", "黄宣", "YELLOW黄宣",
    "胡彦斌", "杜德伟", "庾澄庆", "黄立行", "李玟", "顺子", "萧亚轩", "蔡依林",
    "罗志祥", "BY2", "By2", "S.H.E", "南拳妈妈", "青鸟飞鱼", "至上励合", "江映蓉",
    "张芸京", "温岚", "王心凌", "张韶涵", "林俊杰", "周杰伦", "队长",
    "Bruno Mars", "Justin Timberlake", "Charlie Puth", "Keyshia Cole", "RAYE",
    "Able Heart", "Jessie J", "Meghan Trainor", "Lady Gaga", "Miley Cyrus",
    "Katy Perry", "Rihanna", "Beyoncé", "Dua Lipa", "The Weeknd", "Drake", "Post Malone",
    "Eminem", "Kanye West", "Kendrick Lamar", "SZA", "Doja Cat", "Ne-Yo", "Usher",
    "Chris Brown", "Craig David", "Jason Derulo", "Pharrell Williams", "Robin Thicke",
    "S Club 7", "One Direction", "Backstreet Boys", "NSYNC", "Spice Girls",
    "Britney Spears", "Christina Aguilera", "Justin Bieber", "Shawn Mendes",
    "Ariana Grande", "Camila Cabello", "Carly Rae Jepsen", "Kesha", "Pitbull",
    "Flo Rida", "Black Eyed Peas", "LMFAO", "Álvaro Soler", "Luis Fonsi",
    "Shakira", "Enrique Iglesias", "Sebastián Yatra", "Walk off the Earth",
    "Nicky Youre", "Peder Elias", "Christopher", "The Chainsmokers", "Calvin Harris",
    "Avicii", "Alan Walker", "Marshmello", "Kygo", "Martin Garrix", "Zedd", "Clean Bandit"
}
RNB_GROOVE_LOWER = {a.lower() for a in RNB_GROOVE_ARTISTS}

GROOVE_BAND_ARTISTS = ROCK_BAND_ARTISTS | RNB_GROOVE_ARTISTS
GROOVE_BAND_LOWER = ROCK_BAND_LOWER | RNB_GROOVE_LOWER

WESTERN_ACOUSTIC_COUNTRY_ARTISTS = {
    "Jason Mraz", "Carpenters", "Us The Duo", "Mindy Gledhill", "Josh Turner",
    "Madilyn Bailey", "Minnutes", "Lenka", "Colbie Caillat", "Jason Chen",
    "Jim Reeves", "Carla Bruni", "Boyce Avenue", "Walk off the Earth", "Alison Krauss",
    "Kacey Musgraves", "The Workday Release", "Emily Hearn", "Pajaro Sunrise",
    "Daniela Andrade", "Sara Bareilles", "Stephen Sanchez", "Em Beihold",
    "Paul Anka", "Sugarland", "Carrie Underwood", "Elliot James Reay", "Ed Sheeran",
    "Taylor Swift", "Norah Jones", "Jack Johnson", "John Denver", "Simon & Garfunkel",
    "Bob Dylan", "James Blunt", "Damien Rice", "Passenger", "Vance Joy", "Lumineers",
    "Mumford & Sons", "Laufey", "Lana Del Rey", "Billie Eilish", "Gracie Abrams",
    "Noah Kahan", "Shania Twain", "Dolly Parton", "Johnny Cash", "Ingrid Michaelson",
    "Birdy", "Gabrielle Aplin", "M2M", "Dido", "Jewel", "Sheryl Crow"
}
WESTERN_ACOUSTIC_LOWER = {a.lower() for a in WESTERN_ACOUSTIC_COUNTRY_ARTISTS}

MANDARIN_BALLAD_PRIORITY_ARTISTS = {
    "梁静茹", "林俊杰", "周杰伦", "张惠妹", "林宥嘉", "任然", "王菲", "孙燕姿",
    "莫文蔚", "许嵩", "田馥甄", "汪苏泷", "杨丞琳", "李荣浩", "薛之谦", "黄丽玲",
    "品冠", "范玮琪", "郁可唯", "张杰", "杨宗纬", "颜人中", "刘惜君", "陈楚生",
    "周兴哲", "张碧晨", "周笔畅", "蔡旻佑", "萧煌奇", "黄小琥", "卓文萱", "刘若英",
    "光良", "李圣杰", "林依晨", "胡夏", "周深", "单依纯", "金池", "彭佳慧", "陈洁仪",
    "李代沫", "郭静", "孙楠", "邓丽君", "那英", "何洁", "王铮亮", "魏晨", "梁文音",
    "张信哲", "林志炫", "江语晨", "韩红", "胡歌", "金志文", "曹寅", "元若蓝", "曾沛慈",
    "张韶涵", "王心凌", "阿桑", "丁当", "弦子", "张靓颖", "尚雯婕", "谭维维",
    "阿杜", "游鸿明", "熊天平", "张宇", "巫启贤", "邰正宵", "童安格", "姜育恒",
    "费玉清", "辛晓琪", "许茹芸", "许美静", "彭羚", "李翊君", "伊能静", "苏慧伦",
    "范晓萱", "梁咏琪", "徐怀钰", "温岚", "戴爱玲", "家家", "艾怡良", "徐佳莹",
    "A-Lin", "G.E.M.邓紫棋", "周传雄", "陈小春", "古巨基", "陈奕迅", "张学友",
    "王力宏", "林忆莲", "郑中基"
}

# ---------- 情绪/活力（Mood）核心特征库 ----------
LIVELY_ARTISTS = {
    "王心凌", "蔡依林", "S.H.E", "By2", "BY2", "潘玮柏", "卢广仲", "阿肆", "花粥",
    "大张伟", "旺福", "大嘴巴", "卓文萱", "元若蓝", "林依晨", "罗志祥", "草蜢",
    "海楠", "礼越", "琳谊 Ring", "焦迈奇", "夏日入侵企画", "旅行团乐队", "回春丹",
    "陶喆", "方大同", "王力宏", "杜德伟", "庾澄庆", "徐怀钰", "范晓萱", "梁咏琪",
    "郭静", "江语晨", "南拳妈妈", "至上励合", "江映蓉", "牛奶咖啡", "好妹妹",
    "魏如萱", "自然卷", "陈绮贞", "周杰伦", "汪苏泷", "许嵩",
    "TWICE", "Apink", "T-ara", "T-ARA", "MOMOLAND", "BESTie", "少女时代",
    "Girls' Generation", "Red Velvet", "GFRIEND", "OH MY GIRL", "ITZY", "NewJeans",
    "IVE", "STAYC", "FIFTY FIFTY", "ILLIT", "SHINee", "Sunny Hill", "SS501",
    "Super Junior", "KARA", "SISTAR", "AOA", "EXID", "Crayon Pop", "Orange Caramel",
    "PSY", "Bol4", "脸红的思春期", "AKMU", "乐童音乐家", "Loco", "BIGBANG", "EXO",
    "G-DRAGON", "GD", "权志龙", "ROSÉ", "BTS", "BLACKPINK",
    "Jason Mraz", "Lenka", "Colbie Caillat", "Mindy Gledhill", "Us The Duo",
    "Carly Rae Jepsen", "Bruno Mars", "Justin Timberlake", "Meghan Trainor",
    "Jessie J", "Katy Perry", "Dua Lipa", "S Club 7", "One Direction", "AJR",
    "Maroon 5", "Álvaro Soler", "Sebastián Yatra", "Luis Fonsi", "Shakira",
    "Camila Cabello", "Nicky Youre", "Walk off the Earth", "Miley Cyrus",
    "Taylor Swift", "Charlie Puth", "Peder Elias", "つじあやの", "YOASOBI", "Kacey Musgraves"
}
LIVELY_ARTISTS_LOWER = {a.lower() for a in LIVELY_ARTISTS}

UPBEAT_TITLE_RE = re.compile(
    r"(Remix|DJ|Dance|Party|Funk|Disco|Happy|Lucky|Sunny|Summer|Sweet|Honey|Smile|Jump|Shake|Yes|Sexy|Roly|Chu|Darling|Boom|BUBIBU|뿜뿜|두근두근|APT\.|Dynamite|Waka Waka|爱你|睫毛弯弯|彩虹的微笑|DaDaDa|舞娘|日不落|看我72变|爱情三十六计|布拉格广场|大艺术家|精舞门|爱的主打歌|快乐崇拜|不得不爱|双人舞|爱啦啦|呆头鸟|甜甜的|告白气球|牛仔很忙|本草纲目|阳光宅男|麦芽糖|园游会|简单爱|可爱女人|不潮不用花钱|小酒窝|盖世英雄|花田错|心中的日月|改变自己|恋爱ing|私奔到月球|离开地球表面|派对动物|终结孤单|尬车|失恋阵线联盟|护花使者|红日|半点心|碌卡|我们万岁|重口味|恋爱为何物|处处吻|花花宇宙|大日子|失忆周末|小玩意|好好恋爱|找自己|小镇姑娘|爱很简单|就是爱你|爱我还是他|Susan说|春风吹|Love Song|Singalongsong|BB88|私奔|自由|爱我别走|干杯|小情歌|无与伦比的美丽|旅行的意义|鱼仔|早安晨之美|我在人民广场吃炸鸡|有点甜|小星星|一笑倾城|万有引力|心愿便利贴|恶作剧|非你莫属|专属天使|夏天的风|暖暖|宁夏|小手拉大手|燕尾蝶|第一天|绿光|神奇|欧若拉|素颜|有何不可|早安|快乐|甜蜜|开心|心跳|蹦迪|欢喜|糖果|泡泡)",
    re.I,
)

# 仅保留明确的双字及以上伤感词组或特定经典伤感曲名（彻底移除过泛单字）
SAD_TITLE_RE = re.compile(
    r"(眼泪|心痛|悲伤|绝望|分手|再见|离开|寂寞|孤独|遗憾|后悔|失去|失恋|难过|难舍|舍不得|错过|放手|无能为力|不值得|残忍|荒凉|孤单|委屈|体面|成全|淘汰|倒带|搁浅|说好的幸福呢|安静|退后|最长的电影|可惜没如果|修炼爱情|她说|背对背拥抱|学不会|消愁|像我这样的人|人质|听海|剪爱|连名带姓|解脱|空白格|达尔文|说谎|残酷月光|浪费|演员|丑八怪|你还要我怎样|认真的雪|年少有为|不将就|匆匆那年|红豆|容易受伤的女人|暗涌|暧昧|忽然之间|阴天|盛夏的果实|慢慢喜欢你|当你老了|这世界那么多人|喜帖街|囍帖街|钟无艳|富士山下|最佳损友|十年|好久不见|不要说话|阴天快乐|人来人往|于心有愧|七百年后|一丝不挂|浮夸|苦瓜|单车|沙龙|陀飞轮|K歌之王|不如不见|可惜我是水瓶座|少女的祈祷|再见二丁目|野孩子|小城大事|七友|好心分手|电灯胆|无赖|爱得太迟|必杀技|爱与诚|闭目入神|到此为止|你瞒我瞒|够钟|人非草木|只是太爱你|吻得太逼真|断点|情书|她来听我的演唱会|我真的受伤了|如果这都不算爱|一路上有你|遥远的她|李香兰|秋意浓|一生何求|偏偏喜欢你|千千阙歌|飘雪|人生何处不相逢|讲不出再见|一直很安静|寻人启事|小半|理想三旬|逝年|少年锦时|成都|南山南|安和桥|斑马|董小姐|莉莉安|Sad|Crying|Tears|Heartbreak|Lonely|Goodbye|Someone You Loved|When You're Gone|Make You Feel My Love|She Used To Be Mine|울컥)",
    re.I,
)

ENERGETIC_ARTISTS = {
    "五月天", "五月天 阿信", "张震岳", "伍佰", "伍佰 & China Blue", "动力火车",
    "Beyond", "黑豹乐队", "郑钧", "痛仰乐队", "八三夭", "萧敬腾", "信乐团", "苏见信",
    "逃跑计划", "新裤子", "刺猬", "回春丹", "告五人", "夏日入侵企画", "棱镜乐队",
    "Imagine Dragons", "AC/DC", "Queen", "Linkin Park", "Green Day", "Avril Lavigne",
    "Bob Seger", "Mando Diao", "OneRepublic", "Fall Out Boy", "Alice Merton", "RAYE"
}
ENERGETIC_LOWER = {a.lower() for a in ENERGETIC_ARTISTS}

CHILL_ARTISTS = {
    "陈绮贞", "房东的猫", "魏如萱", "陈婧霏", "落日飞车", "椅子乐团 The Chairs",
    "王若琳", "蔡琴", "孟庭苇", "雷光夏", "小野丽莎", "Carla Bruni", "Carpenters",
    "Norah Jones", "LAUV", "Daniela Andrade", "Emily Hearn", "Pajaro Sunrise",
    "The Workday Release", "Stephen Sanchez", "Paul Anka", "Jim Reeves", "Alison Krauss",
    "Joe Dassin", "Thomas Fersen", "つじあやの", "木村弓", "方大同", "余佳运", "郭顶",
    "李健", "老狼", "朴树", "焦迈奇", "谢春花", "孟慧圆", "万玲琳", "沈以诚", "徐秉龙",
    "陈粒", "Jam", "赵雷", "陈鸿宇", "夏小虎", "刘瑞琦", "Fine乐团", "苏打绿"
}
CHILL_LOWER = {a.lower() for a in CHILL_ARTISTS}
