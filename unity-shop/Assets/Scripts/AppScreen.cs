using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

/// <summary>
/// 연습용 꾸미기 앱 화면이다. 홈, 뽑기, 뽑기 상세, 보관함, 스타일, 공지 탭을 세로 화면 하나에 그린다.
/// 상점 화면(Shop.unity)과 같은 아이템 에셋을 쓰므로 아이템을 고치면 두 화면이 함께 바뀐다.
/// 편집 중에는 Inspector의 Tab 값으로 화면을 바꾸고, 플레이 중에는 버튼으로 바꾼다.
/// </summary>
[ExecuteAlways]
public class AppScreen : MonoBehaviour
{
    public enum Tab { Home, Gacha, GachaDetail, Inventory, Style, Notice }

    public ShopCatalog catalog;
    public Tab tab = Tab.Home;

    [Header("재화")]
    public int happy = 12340;

    [Header("진행 중인 뽑기")]
    public string gachaTitle = "달빛 밤 뽑기";
    public string gachaPeriod = "2026.12.12 12:00 ~ 12.19 23:59";
    public List<ShopItem> gachaItems = new List<ShopItem>();

    [Header("보관함")]
    public string inventoryCategory = "전체";

    [Header("아바타 기본 레이어. 아래에서 위 순서로 쌓는다")]
    public Sprite hairBack;
    public Sprite body;
    public Sprite face;
    public Sprite bottomBasic;
    public Sprite topBasic;
    public Sprite shoesBasic;
    public Sprite hairFront;
    [Tooltip("지금 입고 있는 아이템 ID")]
    public List<string> worn = new List<string>();

    [Header("공지")]
    [Tooltip("공지 그림은 Assets/App/Resources/Notices 의 notice-(id).png 와 notice-(id)-banner.png 를 쓴다")]
    public List<NoticeEntry> noticeBoard = new List<NoticeEntry>
    {
        new NoticeEntry { id = "102", title = "[뽑기] 달빛 밤 뽑기 등장!", tag = "뽑기", date = "2026.12.12" },
        new NoticeEntry { id = "101", title = "[상점] 봄빛 코디 신상 입고!", tag = "상점", date = "2026.12.11" },
    };
    [Tooltip("열어 둔 공지 ID. 비어 있으면 목록을 보여 준다")]
    public string openNotice = "";

    [System.Serializable]
    public class NoticeEntry { public string id, title, tag, date; }

    [Header("둥근 상자 그림 (9분할)")]
    public Sprite round;

    static readonly string[] categories = { "전체", "모자", "얼굴", "헤어장식", "옷", "신발", "소품" };
    // 아이템 분류가 아바타 어느 높이에 쌓이는지 정한다. 숫자가 클수록 위다.
    static readonly Dictionary<string, int> layerOrder = new Dictionary<string, int>
    {
        { "옷", 45 }, { "신발", 55 }, { "소품", 65 }, { "헤어장식", 80 }, { "얼굴", 85 }, { "모자", 90 },
    };

    static readonly Color ink = new Color32(0x2E, 0x24, 0x56, 0xFF);
    static readonly Color soft = new Color32(0x8A, 0x84, 0xA6, 0xFF);
    static readonly Color page = new Color32(0xF4, 0xF1, 0xFB, 0xFF);
    static readonly Color theme = new Color32(0x4B, 0x3C, 0x9E, 0xFF);
    static readonly Color accent = new Color32(0xFF, 0x7A, 0x9C, 0xFF);
    const float width = 720, height = 1280;

    string drawn;

    void OnEnable() { drawn = null; }

    void Update()
    {
        if (catalog == null) return;
        string now = State();
        if (now == drawn) return;
        drawn = now;
        Draw();
    }

    string State()
    {
        var text = new System.Text.StringBuilder();
        text.Append(tab).Append(openNotice).Append(happy).Append(inventoryCategory).Append(string.Join(",", worn)).Append(gachaTitle).Append(gachaPeriod);
        foreach (var item in catalog.items)
            if (item != null)
                text.Append('|').Append(item.displayName).Append(item.rarityLabel).Append(item.price).Append(item.category)
                    .Append(Id(item.listThumbnail)).Append(Id(item.detailThumbnail)).Append(Id(item.inventoryThumbnail)).Append(Id(item.wornSprite));
        foreach (var item in gachaItems) text.Append('#').Append(item == null ? "-" : item.itemId);
        foreach (var sprite in new[] { hairBack, body, face, bottomBasic, topBasic, shoesBasic, hairFront, round }) text.Append(Id(sprite));
        return text.ToString();
    }

    static string Id(Sprite sprite) { return sprite == null ? "-" : sprite.name + sprite.GetHashCode(); }

    void Draw()
    {
        for (int i = transform.childCount - 1; i >= 0; i--)
        {
            var child = transform.GetChild(i).gameObject;
            if (Application.isPlaying) Destroy(child); else DestroyImmediate(child);
        }
        var screen = Box(transform, "화면", 0, 0, width, height, page, false);
        // 화면 비율이 달라도 앱 화면이 가운데에 오게 한다.
        screen.anchorMin = screen.anchorMax = screen.pivot = new Vector2(0.5f, 1);
        screen.anchoredPosition = Vector2.zero;
        var content = Place(screen, "내용:" + tab, 0, 112, width, height - 112 - 108);
        switch (tab)
        {
            case Tab.Home: DrawHome(content); break;
            case Tab.Gacha: DrawGacha(content); break;
            case Tab.GachaDetail: DrawGachaDetail(content); break;
            case Tab.Inventory: DrawInventory(content); break;
            case Tab.Style: DrawStyle(content); break;
            case Tab.Notice: DrawNotice(content); break;
        }
        DrawTop(screen);
        DrawNavigation(screen);
    }

    // 위아래 고정 영역

    void DrawTop(Transform parent)
    {
        var bar = Box(parent, "상단:재화", 0, 0, width, 112, Color.white, false);
        string[] titles = { "홈", "뽑기", "뽑기 상세", "아이템 보관함", "스타일", "공지사항" };
        Label(bar, titles[(int)tab], 32, 40, 360, 48, 34, FontStyle.Bold, ink);
        var wallet = Box(bar, "재화:해피", 452, 36, 240, 52, page, true);
        Box(wallet, "해피 아이콘", 12, 12, 28, 28, accent, true);
        Label(wallet, happy.ToString("N0") + " 해피", 50, 10, 180, 34, 24, FontStyle.Bold, ink, TextAnchor.MiddleRight);
    }

    void DrawNavigation(Transform parent)
    {
        var bar = Box(parent, "하단:탭", 0, height - 108, width, 108, Color.white, false);
        var tabs = new[] { Tab.Home, Tab.Gacha, Tab.Inventory, Tab.Style, Tab.Notice };
        string[] names = { "홈", "뽑기", "보관함", "스타일", "공지" };
        for (int i = 0; i < tabs.Length; i++)
        {
            bool on = tab == tabs[i] || (tabs[i] == Tab.Gacha && tab == Tab.GachaDetail);
            var button = Place(bar, "탭:" + names[i], i * 144, 0, 144, 108);
            Box(button, "아이콘", 52, 18, 40, 40, on ? theme : new Color32(0xDD, 0xD8, 0xEE, 0xFF), true);
            Label(button, names[i], 0, 64, 144, 32, 20, on ? FontStyle.Bold : FontStyle.Normal, on ? theme : soft, TextAnchor.MiddleCenter);
            Click(button, tabs[i]);
        }
    }

    // 탭별 화면

    void DrawHome(Transform parent)
    {
        var banner = Box(parent, "배너:" + gachaTitle, 24, 24, 672, 280, theme, true);
        Label(banner, "지금 진행 중", 32, 28, 300, 30, 20, FontStyle.Normal, new Color32(0xD6, 0xCF, 0xFF, 0xFF));
        Label(banner, gachaTitle, 32, 60, 400, 52, 38, FontStyle.Bold, Color.white);
        Label(banner, gachaPeriod, 32, 116, 400, 30, 18, FontStyle.Normal, new Color32(0xD6, 0xCF, 0xFF, 0xFF));
        for (int i = 0; i < gachaItems.Count && i < 3; i++)
            if (gachaItems[i] != null)
            {
                var frame = Box(banner, "item:" + gachaItems[i].itemId, 32 + i * 128, 160, 112, 112, Color.white, true);
                Picture(frame, gachaItems[i].listThumbnail, gachaItems[i].tint, 8, 8, 96);
            }
        Click(banner, Tab.Gacha);

        string[] menus = { "상점", "뽑기", "보관함", "스타일", "공지", "친구", "미션", "설정" };
        Tab[] goes = { Tab.Gacha, Tab.Gacha, Tab.Inventory, Tab.Style, Tab.Notice, Tab.Home, Tab.Home, Tab.Home };
        Color32[] colors = { new Color32(0xFF, 0xD6, 0xE0, 255), new Color32(0xE2, 0xDB, 0xFF, 255), new Color32(0xD3, 0xF2, 0xE9, 255),
            new Color32(0xFF, 0xE6, 0xCC, 255), new Color32(0xDB, 0xEC, 0xFF, 255), new Color32(0xEE, 0xEE, 0xEE, 255),
            new Color32(0xEE, 0xEE, 0xEE, 255), new Color32(0xEE, 0xEE, 0xEE, 255) };
        Label(parent, "메뉴", 32, 330, 300, 40, 26, FontStyle.Bold, ink);
        for (int i = 0; i < menus.Length; i++)
        {
            var tile = Box(parent, "메뉴:" + menus[i], 24 + i % 4 * 172, 384 + i / 4 * 200, 156, 180, Color.white, true);
            Box(tile, "아이콘", 38, 24, 80, 80, colors[i], true);
            Label(tile, menus[i], 0, 116, 156, 36, 22, FontStyle.Bold, i < 5 ? ink : soft, TextAnchor.MiddleCenter);
            if (i >= 5) Label(tile, "준비 중", 0, 146, 156, 24, 15, FontStyle.Normal, soft, TextAnchor.MiddleCenter);
            Click(tile, goes[i]);
        }
    }

    void DrawGacha(Transform parent)
    {
        var card = Box(parent, "뽑기:" + gachaTitle, 24, 24, 672, 760, Color.white, true);
        var head = Box(card, "뽑기 배너", 0, 0, 672, 220, theme, true);
        Label(head, gachaTitle, 32, 48, 600, 56, 40, FontStyle.Bold, Color.white);
        Label(head, gachaPeriod, 32, 114, 600, 32, 20, FontStyle.Normal, new Color32(0xD6, 0xCF, 0xFF, 0xFF));
        Label(card, "등장 아이템", 32, 248, 300, 36, 24, FontStyle.Bold, ink);
        for (int i = 0; i < gachaItems.Count && i < 3; i++)
        {
            var item = gachaItems[i];
            if (item == null) continue;
            var slot = Box(card, "item:" + item.itemId, 32 + i * 208, 296, 192, 268, page, true);
            Picture(slot, item.listThumbnail, item.tint, 16, 16, 160);
            Label(slot, item.displayName, 0, 184, 192, 32, 21, FontStyle.Bold, ink, TextAnchor.MiddleCenter);
            Badge(slot, item.rarityLabel, 46, 222, 100);
        }
        var detail = Box(card, "버튼:상세 보기", 32, 596, 608, 64, page, true);
        Label(detail, "확률과 아이템 상세 보기  >", 0, 0, 608, 64, 22, FontStyle.Normal, theme, TextAnchor.MiddleCenter);
        Click(detail, Tab.GachaDetail);
        var once = Box(card, "버튼:1회 뽑기", 32, 676, 296, 64, theme, true);
        Label(once, "1회 뽑기  300 해피", 0, 0, 296, 64, 22, FontStyle.Bold, Color.white, TextAnchor.MiddleCenter);
        var ten = Box(card, "버튼:10회 뽑기", 344, 676, 296, 64, accent, true);
        Label(ten, "10회 뽑기  3,000 해피", 0, 0, 296, 64, 22, FontStyle.Bold, Color.white, TextAnchor.MiddleCenter);
    }

    void DrawGachaDetail(Transform parent)
    {
        var back = Place(parent, "버튼:뒤로", 24, 16, 200, 48);
        Label(back, "<  " + gachaTitle, 8, 0, 400, 48, 24, FontStyle.Bold, theme);
        Click(back, Tab.Gacha);
        for (int i = 0; i < gachaItems.Count; i++)
        {
            var item = gachaItems[i];
            if (item == null) continue;
            var row = Box(parent, "detail:" + item.itemId, 24, 80 + i * 196, 672, 180, Color.white, true);
            var frame = Box(row, "그림 칸", 16, 16, 148, 148, page, true);
            Picture(frame, item.detailThumbnail, item.tint, 6, 6, 136);
            Label(row, item.displayName, 188, 26, 460, 44, 30, FontStyle.Bold, ink);
            Badge(row, item.rarityLabel, 188, 80, 120);
            Label(row, item.price.ToString("N0") + " 해피", 188, 120, 460, 36, 24, FontStyle.Normal, ink);
        }
        Label(parent, "연습용 화면입니다. 실제 게임과 관계없습니다.", 24, 80 + gachaItems.Count * 196 + 8, 672, 30, 16, FontStyle.Normal, soft, TextAnchor.MiddleCenter);
    }

    void DrawInventory(Transform parent)
    {
        for (int i = 0; i < categories.Length; i++)
        {
            bool on = categories[i] == inventoryCategory;
            var chip = Box(parent, "분류:" + categories[i], 24 + i * 96, 20, 88, 48, on ? theme : Color.white, true);
            Label(chip, categories[i], 0, 0, 88, 48, 18, on ? FontStyle.Bold : FontStyle.Normal, on ? Color.white : ink, TextAnchor.MiddleCenter);
            string name = categories[i];
            Click(chip, () => inventoryCategory = name);
        }
        int shown = 0;
        foreach (var item in catalog.items)
        {
            if (item == null || (inventoryCategory != "전체" && item.category != inventoryCategory)) continue;
            var cell = Box(parent, "inventory:" + item.itemId, 24 + shown % 5 * 136, 92 + shown / 5 * 172, 124, 160, Color.white, true);
            Picture(cell, item.inventoryThumbnail, item.tint, 10, 10, 104);
            string mark = item.rarityLabel == "슈퍼레어" ? "S" : item.rarityLabel == "레어" ? "R" : "N";
            var badge = Box(cell, "등급:" + mark, 6, 6, 32, 32, RarityColor(item.rarityLabel), true);
            Label(badge, mark, 0, 0, 32, 32, 18, FontStyle.Bold, Color.white, TextAnchor.MiddleCenter);
            Label(cell, "×" + (1 + item.price % 3), 60, 92, 56, 24, 17, FontStyle.Bold, ink, TextAnchor.MiddleRight);
            Label(cell, item.displayName, 0, 120, 124, 30, 16, FontStyle.Normal, ink, TextAnchor.MiddleCenter);
            shown++;
        }
        if (shown == 0) Label(parent, "이 분류의 아이템이 없습니다.", 24, 120, 672, 40, 20, FontStyle.Normal, soft, TextAnchor.MiddleCenter);
    }

    void DrawStyle(Transform parent)
    {
        var stage = Box(parent, "아바타 무대", 24, 16, 672, 560, Color.white, true);
        var avatar = Place(stage, "아바타", 161, 10, 350, 560);
        // 레이어를 아래에서 위로 쌓는다. 하이어라키에서도 이 순서 그대로 보인다.
        var layers = new List<KeyValuePair<int, KeyValuePair<string, Sprite>>>();
        var wearing = new Dictionary<string, ShopItem>();
        foreach (var item in catalog.items)
            if (item != null && worn.Contains(item.itemId) && !string.IsNullOrEmpty(item.category)) wearing[item.category] = item;
        Layer(layers, 10, "layer:hair-back", hairBack);
        Layer(layers, 20, "layer:body", body);
        Layer(layers, 30, "layer:face", face);
        if (!wearing.ContainsKey("옷"))
        {
            Layer(layers, 40, "layer:bottom-basic", bottomBasic);
            Layer(layers, 42, "layer:top-basic", topBasic);
        }
        if (!wearing.ContainsKey("신발")) Layer(layers, 55, "layer:shoes-basic", shoesBasic);
        Layer(layers, 70, "layer:hair-front", hairFront);
        foreach (var pair in wearing)
            Layer(layers, layerOrder.ContainsKey(pair.Key) ? layerOrder[pair.Key] : 75, "layer:item:" + pair.Value.itemId, pair.Value.wornSprite);
        layers.Sort((a, b) => a.Key.CompareTo(b.Key));
        foreach (var layer in layers)
        {
            var image = Place(avatar, layer.Value.Key, 0, 0, 350, 560).gameObject.AddComponent<Image>();
            image.sprite = layer.Value.Value;
            image.color = layer.Value.Value == null ? new Color(1, 0, 1, 0.4f) : Color.white;
            image.raycastTarget = false;
        }

        Label(parent, "옷장  (누르면 입고 벗습니다)", 32, 596, 600, 36, 22, FontStyle.Bold, ink);
        int shown = 0;
        foreach (var item in catalog.items)
        {
            if (item == null || string.IsNullOrEmpty(item.category)) continue;
            bool on = worn.Contains(item.itemId);
            var cell = Box(parent, "wardrobe:" + item.itemId, 24 + shown % 6 * 112, 644 + shown / 6 * 128, 104, 120, on ? new Color32(0xE2, 0xDB, 0xFF, 255) : Color.white, true);
            Picture(cell, item.inventoryThumbnail, item.tint, 12, 6, 80);
            Label(cell, on ? "착용 중" : item.category, 0, 88, 104, 28, 15, on ? FontStyle.Bold : FontStyle.Normal, on ? theme : soft, TextAnchor.MiddleCenter);
            string id = item.itemId;
            Click(cell, () => Toggle(id));
            shown++;
        }
    }

    void DrawNotice(Transform parent)
    {
        var opened = noticeBoard.Find(n => n.id == openNotice);
        if (opened != null) { DrawNoticeImage(parent, opened); return; }
        for (int i = 0; i < noticeBoard.Count; i++)
        {
            var notice = noticeBoard[i];
            var card = Box(parent, "notice:" + notice.id, 24, 24 + i * 300, 672, 284, Color.white, true);
            var banner = Place(card, "배너", 16, 16, 640, 177).gameObject.AddComponent<Image>();
            banner.sprite = Resources.Load<Sprite>("Notices/notice-" + notice.id + "-banner");
            banner.color = banner.sprite == null ? Color.magenta : Color.white;
            banner.raycastTarget = false;
            Label(card, notice.title, 20, 204, 632, 40, 24, FontStyle.Bold, ink);
            Box(card, "분류", 20, 246, 64, 28, page, true);
            Label(card, notice.tag, 20, 246, 64, 28, 15, FontStyle.Normal, theme, TextAnchor.MiddleCenter);
            Label(card, notice.date, 96, 246, 200, 28, 15, FontStyle.Normal, soft);
            string id = notice.id;
            Click(card, () => openNotice = id);
        }
    }

    void DrawNoticeImage(Transform parent, NoticeEntry notice)
    {
        var back = Place(parent, "버튼:공지 목록", 24, 16, 400, 48);
        Label(back, "<  공지사항", 8, 0, 400, 48, 24, FontStyle.Bold, theme);
        Click(back, () => openNotice = "");
        Label(parent, notice.title, 32, 72, 656, 40, 24, FontStyle.Bold, ink);
        // 공지는 그림 한 장이다. 세로로 길어서 끌어 내려 본다.
        var view = Box(parent, "공지 그림:" + notice.id, 24, 124, 672, 920, Color.white, true);
        view.gameObject.AddComponent<RectMask2D>();
        view.GetComponent<Image>().raycastTarget = true;
        var sprite = Resources.Load<Sprite>("Notices/notice-" + notice.id);
        float tall = sprite == null ? 920 : 672 * sprite.rect.height / sprite.rect.width;
        var picture = Place(view, "그림", 0, 0, 672, tall);
        var image = picture.gameObject.AddComponent<Image>();
        image.sprite = sprite;
        image.color = sprite == null ? Color.magenta : Color.white;
        image.raycastTarget = false;
        var scroll = view.gameObject.AddComponent<ScrollRect>();
        scroll.content = picture;
        scroll.viewport = view;
        scroll.horizontal = false;
        scroll.movementType = ScrollRect.MovementType.Clamped;
        scroll.scrollSensitivity = 40;
    }

    void Toggle(string id)
    {
        var item = catalog.items.Find(x => x != null && x.itemId == id);
        if (item == null) return;
        if (worn.Contains(id)) { worn.Remove(id); return; }
        // 같은 분류는 한 벌만 입는다.
        worn.RemoveAll(other => catalog.items.Exists(x => x != null && x.itemId == other && x.category == item.category));
        worn.Add(id);
    }

    static void Layer(List<KeyValuePair<int, KeyValuePair<string, Sprite>>> layers, int order, string name, Sprite sprite)
    {
        layers.Add(new KeyValuePair<int, KeyValuePair<string, Sprite>>(order, new KeyValuePair<string, Sprite>(name, sprite)));
    }

    // 그리기 도구

    static Color RarityColor(string rarity)
    {
        if (rarity == "슈퍼레어") return new Color32(0x8A, 0x5C, 0xF6, 0xFF);
        if (rarity == "레어") return new Color32(0xFF, 0x7A, 0x9C, 0xFF);
        return new Color32(0x9C, 0xA3, 0xB5, 0xFF);
    }

    void Badge(Transform parent, string rarity, float x, float y, float w)
    {
        var badge = Box(parent, "등급:" + rarity, x, y, w, 32, RarityColor(rarity), true);
        Label(badge, rarity, 0, 0, w, 32, 17, FontStyle.Bold, Color.white, TextAnchor.MiddleCenter);
    }

    void Click(Transform target, Tab to) { AddButton(target, () => tab = to); }

    void Click(Transform target, System.Action action) { AddButton(target, action); }

    static void AddButton(Transform target, System.Action action)
    {
        var graphic = target.GetComponent<Graphic>();
        if (graphic == null)
        {
            graphic = target.gameObject.AddComponent<Image>();
            graphic.color = Color.clear;
        }
        graphic.raycastTarget = true;
        target.gameObject.AddComponent<Button>().onClick.AddListener(() => action());
    }

    static RectTransform Place(Transform parent, string name, float x, float y, float w, float h)
    {
        var made = new GameObject(name, typeof(RectTransform));
        // 그릴 때마다 새로 만드는 것이라 씬 파일에는 남기지 않는다.
        made.hideFlags = HideFlags.DontSave;
        var rect = made.GetComponent<RectTransform>();
        rect.SetParent(parent, false);
        rect.anchorMin = rect.anchorMax = rect.pivot = new Vector2(0, 1);
        rect.anchoredPosition = new Vector2(x, -y);
        rect.sizeDelta = new Vector2(w, h);
        return rect;
    }

    RectTransform Box(Transform parent, string name, float x, float y, float w, float h, Color color, bool rounded)
    {
        var rect = Place(parent, name, x, y, w, h);
        var image = rect.gameObject.AddComponent<Image>();
        image.color = color;
        image.raycastTarget = false;
        if (rounded && round != null)
        {
            image.sprite = round;
            image.type = Image.Type.Sliced;
        }
        return rect;
    }

    static void Picture(Transform parent, Sprite sprite, Color tint, float x, float y, float size)
    {
        var image = Place(parent, "thumbnail", x, y, size, size).gameObject.AddComponent<Image>();
        image.sprite = sprite;
        // 그림이 비어 있으면 눈에 띄게 분홍으로 칠한다.
        image.color = sprite == null ? Color.magenta : tint;
        image.raycastTarget = false;
    }

    static void Label(Transform parent, string value, float x, float y, float w, float h, int size, FontStyle style, Color color,
        TextAnchor align = TextAnchor.MiddleLeft)
    {
        var text = Place(parent, "글자", x, y, w, h).gameObject.AddComponent<Text>();
        text.font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        text.text = value;
        text.fontSize = size;
        text.fontStyle = style;
        text.color = color;
        text.alignment = align;
        text.horizontalOverflow = HorizontalWrapMode.Overflow;
        text.raycastTarget = false;
    }
}
