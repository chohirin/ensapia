using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

/// <summary>
/// 연습용 앱 화면(Assets/App.unity)을 처음 한 번 만든다. 상점 화면(Shop.unity)은 건드리지 않는다.
/// 아이템 에셋에 보관함 분류, 보관함 그림, 입은 모습 그림이 비어 있으면 채운다. 이미 값이 있으면 그대로 둔다.
/// </summary>
public static class AppSetup
{
    const string scenePath = "Assets/App.unity";
    const string avatarFolder = "Assets/App/Avatar/";

    static readonly Dictionary<string, string> categories = new Dictionary<string, string>
    {
        { "moonlight-hat", "모자" }, { "sky-glasses", "얼굴" }, { "strawberry-ribbon", "헤어장식" },
        { "mint-dress", "옷" }, { "lavender-shoes", "신발" }, { "peach-bag", "소품" },
    };
    // 시연용으로 일부러 구버전 입은 모습을 건다. 상점 그림은 v3인데 아바타는 v2가 남은 상황이다.
    static readonly Dictionary<string, string> wornPictures = new Dictionary<string, string>
    {
        { "moonlight-hat", "moonlight-hat-worn-v2" },
    };

    [InitializeOnLoadMethod]
    static void OnLoad()
    {
        EditorApplication.delayCall += () =>
        {
            if (Application.isBatchMode || !File.Exists("Assets/Items/shop-catalog.asset")) return;
            FillItems();
            if (!File.Exists(scenePath)) Create();
        };
    }

    [MenuItem("Tracky/앱 화면 다시 만들기")]
    static void Rebuild()
    {
        FillItems();
        Create();
        EditorSceneManager.OpenScene(scenePath);
    }

    static void FillItems()
    {
        bool changed = false;
        foreach (var guid in AssetDatabase.FindAssets("t:ShopItem"))
        {
            var item = AssetDatabase.LoadAssetAtPath<ShopItem>(AssetDatabase.GUIDToAssetPath(guid));
            if (item == null || !categories.ContainsKey(item.itemId)) continue;
            string folder = "Assets/Items/" + item.itemId + "/";
            if (string.IsNullOrEmpty(item.category)) { item.category = categories[item.itemId]; changed = true; }
            if (item.inventoryThumbnail == null) { item.inventoryThumbnail = item.listThumbnail; changed = item.inventoryThumbnail != null || changed; }
            if (item.wornSprite == null)
            {
                string name = wornPictures.ContainsKey(item.itemId) ? wornPictures[item.itemId] : item.itemId + "-worn";
                item.wornSprite = Load(folder + name + ".png");
                changed = item.wornSprite != null || changed;
            }
            if (changed) EditorUtility.SetDirty(item);
        }
        if (changed) AssetDatabase.SaveAssets();
    }

    static Sprite Load(string path)
    {
        var sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
        if (sprite == null && File.Exists(path))
        {
            // 스크립트보다 그림이 먼저 들어온 첫 실행이다. 스프라이트 설정으로 다시 들인다.
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
        }
        return sprite;
    }

    static void Create()
    {
        // 지금 열린 장면을 닫지 않도록 새 장면을 옆에 열어 만들고 닫는다.
        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
        var camera = new GameObject("App Camera", typeof(Camera)).GetComponent<Camera>();
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color32(0xF4, 0xF1, 0xFB, 0xFF);
        camera.orthographic = true;
        UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(camera.gameObject, scene);

        var root = new GameObject("앱 화면", typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster));
        UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(root, scene);
        var canvas = root.GetComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceCamera;
        canvas.worldCamera = camera;
        var scaler = root.GetComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(720, 1280);
        scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;

        var app = root.AddComponent<AppScreen>();
        app.catalog = AssetDatabase.LoadAssetAtPath<ShopCatalog>("Assets/Items/shop-catalog.asset");
        foreach (var id in new[] { "moonlight-hat", "strawberry-ribbon", "sky-glasses" })
        {
            var item = AssetDatabase.LoadAssetAtPath<ShopItem>("Assets/Items/" + id + "/" + id + ".asset");
            if (item != null) app.gachaItems.Add(item);
        }
        app.hairBack = Load(avatarFolder + "hair-back.png");
        app.body = Load(avatarFolder + "body.png");
        app.face = Load(avatarFolder + "face.png");
        app.bottomBasic = Load(avatarFolder + "bottom-basic.png");
        app.topBasic = Load(avatarFolder + "top-basic.png");
        app.shoesBasic = Load(avatarFolder + "shoes-basic.png");
        app.hairFront = Load(avatarFolder + "hair-front.png");
        app.round = Load("Assets/App/UI/round.png");
        app.worn.AddRange(new[] { "moonlight-hat", "mint-dress" });

        var events = new GameObject("EventSystem", typeof(EventSystem), typeof(StandaloneInputModule));
        UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(events, scene);
        EditorSceneManager.SaveScene(scene, scenePath);
        EditorSceneManager.CloseScene(scene, true);

        var scenes = new List<EditorBuildSettingsScene>(EditorBuildSettings.scenes);
        if (!scenes.Exists(s => s.path == scenePath)) scenes.Add(new EditorBuildSettingsScene(scenePath, true));
        EditorBuildSettings.scenes = scenes.ToArray();
        Debug.Log("Tracky 앱 화면을 만들었습니다. Assets/App.unity를 여세요.");
    }
}

/// <summary>앱 화면 그림을 스프라이트로 들인다. 둥근 상자는 모서리가 늘어나지 않게 9분할로 쓴다.</summary>
public class AppArtImporter : AssetPostprocessor
{
    void OnPreprocessTexture()
    {
        if (!assetPath.StartsWith("Assets/App/")) return;
        var importer = (TextureImporter)assetImporter;
        importer.textureType = TextureImporterType.Sprite;
        importer.spriteImportMode = SpriteImportMode.Single;
        importer.mipmapEnabled = false;
        importer.textureCompression = TextureImporterCompression.Uncompressed;
        if (assetPath.EndsWith("round.png")) importer.spriteBorder = new Vector4(24, 24, 24, 24);
    }
}
