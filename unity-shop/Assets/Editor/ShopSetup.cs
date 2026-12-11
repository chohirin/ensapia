using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

/// <summary>연습용 상점을 처음 한 번 만든다. 이미 있으면 건드리지 않는다.</summary>
public static class ShopSetup
{
    const string scenePath = "Assets/Shop.unity";
    const string catalogPath = "Assets/Items/shop-catalog.asset";

    [InitializeOnLoadMethod]
    static void OnLoad()
    {
        EditorApplication.delayCall += () =>
        {
            if (!File.Exists(catalogPath) && !Application.isBatchMode) Create();
        };
    }

    /// <summary>명령줄에서 프로젝트를 준비할 때 쓴다.</summary>
    public static void Prepare()
    {
        if (!File.Exists(catalogPath)) Create();
        ShopExporter.Export();
    }

    static void Create()
    {
        var catalog = ScriptableObject.CreateInstance<ShopCatalog>();
        catalog.title = "상점 신규 아이템";
        catalog.currency = "해피";
        catalog.items.Add(Make("strawberry-ribbon", "딸기 리본", "레어", 120, "strawberry-ribbon"));
        catalog.items.Add(Make("mint-dress", "민트 원피스", "슈퍼레어", 450, "mint-dress"));
        catalog.items.Add(Make("lavender-shoes", "라벤더 구두", "레어", 180, "lavender-shoes"));
        catalog.items.Add(Make("moonlight-hat", "달빛 모자", "슈퍼레어", 480, "moonlight-hat-v2"));
        catalog.items.Add(Make("peach-bag", "복숭아 가방", "레어", 200, "peach-bag"));
        catalog.items.Add(Make("sky-glasses", "하늘 안경", "노멀", 80, "sky-glasses"));
        AssetDatabase.CreateAsset(catalog, catalogPath);
        AssetDatabase.SaveAssets();

        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        var camera = new GameObject("Main Camera", typeof(Camera)).GetComponent<Camera>();
        camera.tag = "MainCamera";
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color32(0xFA, 0xF9, 0xFD, 0xFF);

        var screen = new GameObject("상점 화면", typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster));
        var canvas = screen.GetComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceCamera;
        canvas.worldCamera = camera;
        var scaler = screen.GetComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1416, 820);
        scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
        screen.AddComponent<ShopScreen>().catalog = catalog;
        new GameObject("EventSystem", typeof(EventSystem), typeof(StandaloneInputModule));
        EditorSceneManager.SaveScene(scene, scenePath);
    }

    static ShopItem Make(string id, string name, string rarity, int price, string picture)
    {
        var item = ScriptableObject.CreateInstance<ShopItem>();
        item.itemId = id;
        item.displayName = name;
        item.rarityLabel = rarity;
        item.price = price;
        string path = "Assets/Items/" + id + "/" + picture + ".png";
        var sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
        if (sprite == null)
        {
            // 스크립트보다 그림이 먼저 들어온 첫 실행이다. 스프라이트 설정으로 다시 들인다.
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
        }
        item.listThumbnail = item.detailThumbnail = sprite;
        AssetDatabase.CreateAsset(item, "Assets/Items/" + id + "/" + id + ".asset");
        return item;
    }
}
