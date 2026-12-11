using UnityEngine;
using UnityEngine.UI;

/// <summary>상점 목록과 상세를 한 화면에 그린다. 편집 중에도 아이템을 바꾸면 바로 반영된다.</summary>
[ExecuteAlways]
public class ShopScreen : MonoBehaviour
{
    public ShopCatalog catalog;
    public string selectedId = "moonlight-hat";

    static readonly Color ink = new Color32(0x2E, 0x24, 0x56, 0xFF);
    static readonly Color card = Color.white;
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
        var text = new System.Text.StringBuilder(selectedId);
        foreach (var item in catalog.items)
            if (item != null)
                text.Append('|').Append(item.displayName).Append(item.rarityLabel).Append(item.price)
                    .Append(item.tint).Append(Id(item.listThumbnail)).Append(',').Append(Id(item.detailThumbnail));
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

        Label(transform, catalog.title, 32, 24, 600, 48, 32, FontStyle.Bold);
        for (int i = 0; i < catalog.items.Count; i++)
        {
            var item = catalog.items[i];
            if (item == null) continue;
            var box = Box(transform, "item:" + item.itemId, 32 + i % 3 * 296, 90 + i / 3 * 359, 280, 339, card);
            Picture(box, item.listThumbnail, item.tint, 12, 12, 256);
            Label(box, item.displayName + "  " + item.rarityLabel, 12, 276, 256, 28, 18, FontStyle.Bold);
            Label(box, item.price + " " + catalog.currency, 12, 306, 256, 24, 14, FontStyle.Normal);
            string id = item.itemId;
            box.gameObject.AddComponent<Button>().onClick.AddListener(() => selectedId = id);
        }

        var picked = catalog.items.Find(item => item != null && item.itemId == selectedId);
        if (picked == null) return;
        Label(transform, "상점 상세", 944, 24, 400, 48, 32, FontStyle.Bold);
        var detail = Box(transform, "detail:" + picked.itemId, 944, 90, 440, 698, card);
        Picture(detail, picked.detailThumbnail, picked.tint, 20, 20, 400);
        Label(detail, picked.displayName, 20, 440, 400, 40, 28, FontStyle.Bold);
        Label(detail, picked.rarityLabel, 20, 486, 400, 30, 18, FontStyle.Normal);
        Label(detail, picked.price + " " + catalog.currency, 20, 520, 400, 30, 20, FontStyle.Normal);
    }

    static RectTransform Place(Transform parent, string name, float x, float y, float width, float height)
    {
        var made = new GameObject(name, typeof(RectTransform));
        // 그릴 때마다 새로 만드는 것이라 씬 파일에는 남기지 않는다.
        made.hideFlags = HideFlags.DontSave;
        var rect = made.GetComponent<RectTransform>();
        rect.SetParent(parent, false);
        rect.anchorMin = rect.anchorMax = rect.pivot = new Vector2(0, 1);
        rect.anchoredPosition = new Vector2(x, -y);
        rect.sizeDelta = new Vector2(width, height);
        return rect;
    }

    static RectTransform Box(Transform parent, string name, float x, float y, float width, float height, Color color)
    {
        var rect = Place(parent, name, x, y, width, height);
        rect.gameObject.AddComponent<Image>().color = color;
        return rect;
    }

    static void Picture(Transform parent, Sprite sprite, Color tint, float x, float y, float size)
    {
        var image = Place(parent, "thumbnail", x, y, size, size).gameObject.AddComponent<Image>();
        image.sprite = sprite;
        image.color = sprite == null ? Color.magenta : tint;
        image.raycastTarget = false;
    }

    static void Label(Transform parent, string value, float x, float y, float width, float height, int size, FontStyle style)
    {
        var text = Place(parent, "글자", x, y, width, height).gameObject.AddComponent<Text>();
        text.font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        text.text = value;
        text.fontSize = size;
        text.fontStyle = style;
        text.color = ink;
        text.raycastTarget = false;
    }
}
