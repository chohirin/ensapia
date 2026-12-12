using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using UnityEditor;
using UnityEngine;

/// <summary>
/// 상점 아이템이 지금 가리키는 그림을 검수 에이전트가 읽을 파일로 내보낸다.
/// 아이템이나 그림을 저장하면 저절로 돈다. 빌드 서버에서는 아래 명령으로 돌린다.
///   Unity -batchmode -quit -projectPath (폴더) -executeMethod ShopExporter.Export
/// </summary>
public class ShopExporter : AssetPostprocessor
{
    const string itemsFolder = "Assets/Items/";

    [Serializable] class Surface { public string slot, asset_path, guid, tint, image, sha256, error; }
    // 이름, 등급, 가격도 함께 내보낸다. 에이전트가 공지와 합의 내용과 견준다.
    [Serializable] class Item { public string item_id, name, rarity; public int price; public List<Surface> surfaces = new List<Surface>(); }
    [Serializable] class Manifest
    {
        public int format = 1;
        public string project, unity_version, exported_at;
        public List<Item> items = new List<Item>();
    }

    static string Folder { get { return Path.Combine(Path.GetDirectoryName(Application.dataPath), "Exports", "shop"); } }

    void OnPreprocessTexture()
    {
        if (!assetPath.StartsWith(itemsFolder)) return;
        var importer = (TextureImporter)assetImporter;
        importer.textureType = TextureImporterType.Sprite;
        importer.spriteImportMode = SpriteImportMode.Single;
        importer.mipmapEnabled = false;
        // 압축하면 색이 흔들려 승인본과 견주기 어렵다. 내보낼 때 픽셀도 읽어야 한다.
        importer.textureCompression = TextureImporterCompression.Uncompressed;
        importer.isReadable = true;
    }

    static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
    {
        foreach (var list in new[] { imported, deleted, moved })
            foreach (var path in list)
                if (path.StartsWith(itemsFolder))
                {
                    // 여러 파일이 한꺼번에 들어와도 한 번만 내보낸다.
                    EditorApplication.delayCall -= Export;
                    EditorApplication.delayCall += Export;
                    return;
                }
    }

    [MenuItem("Tracky/지금 내보내기")]
    public static void Export()
    {
        Directory.CreateDirectory(Path.Combine(Folder, "images"));
        var manifest = new Manifest
        {
            project = Application.productName,
            unity_version = Application.unityVersion,
            exported_at = DateTimeOffset.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.ffffffzzz"),
        };
        foreach (var guid in AssetDatabase.FindAssets("t:ShopItem"))
        {
            var item = AssetDatabase.LoadAssetAtPath<ShopItem>(AssetDatabase.GUIDToAssetPath(guid));
            if (item == null || string.IsNullOrEmpty(item.itemId)) continue;
            var entry = new Item { item_id = item.itemId, name = item.displayName, rarity = item.rarityLabel, price = item.price };
            entry.surfaces.Add(Write(item, "shop-list", item.listThumbnail));
            entry.surfaces.Add(Write(item, "shop-detail", item.detailThumbnail));
            manifest.items.Add(entry);
        }
        // 그림을 다 쓴 뒤 목록을 바꾼다. 에이전트는 해시를 맞춰 보고 덜 쓴 그림을 걸러낸다.
        Replace(Path.Combine(Folder, "manifest.json"), new System.Text.UTF8Encoding(false).GetBytes(JsonUtility.ToJson(manifest, true)));
        Debug.Log("Tracky 내보내기 완료. 아이템 " + manifest.items.Count + "개");
    }

    static Surface Write(ShopItem item, string slot, Sprite sprite)
    {
        var surface = new Surface { slot = slot, tint = "#" + ColorUtility.ToHtmlStringRGBA(item.tint), error = "" };
        if (sprite == null)
        {
            surface.error = "그림이 비어 있습니다.";
            return surface;
        }
        surface.asset_path = AssetDatabase.GetAssetPath(sprite);
        surface.guid = AssetDatabase.AssetPathToGUID(surface.asset_path);
        if (!sprite.texture.isReadable)
        {
            surface.error = "픽셀을 읽을 수 없는 그림입니다. Assets/Items 안의 그림을 써야 합니다.";
            return surface;
        }
        var area = sprite.rect;
        var copy = new Texture2D((int)area.width, (int)area.height, TextureFormat.RGBA32, false);
        var pixels = sprite.texture.GetPixels((int)area.x, (int)area.y, copy.width, copy.height);
        if (item.tint != Color.white)
            for (int i = 0; i < pixels.Length; i++) pixels[i] *= item.tint;
        copy.SetPixels(pixels);
        copy.Apply();
        var png = copy.EncodeToPNG();
        UnityEngine.Object.DestroyImmediate(copy);

        surface.image = "images/" + item.itemId + "-" + slot + ".png";
        using (var sha = SHA256.Create())
            surface.sha256 = BitConverter.ToString(sha.ComputeHash(png)).Replace("-", "").ToLowerInvariant();
        Replace(Path.Combine(Folder, surface.image), png);
        return surface;
    }

    static void Replace(string path, byte[] content)
    {
        var temp = path + ".tmp";
        File.WriteAllBytes(temp, content);
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                if (File.Exists(path)) File.Replace(temp, path, null); else File.Move(temp, path);
                return;
            }
            catch (IOException)
            {
                // 에이전트가 마침 읽는 중이면 잠깐 막힌다.
                if (attempt == 20) throw;
                System.Threading.Thread.Sleep(50);
            }
        }
    }
}
