using UnityEngine;

/// <summary>
/// 상점 아이템 하나. 목록과 상세가 그림을 따로 가리킨다.
/// 한쪽만 갈아 끼우면 다른 쪽에 구버전이 남는 상황을 그대로 만들 수 있다.
/// </summary>
[CreateAssetMenu(menuName = "Tracky/상점 아이템")]
public class ShopItem : ScriptableObject
{
    public string itemId;
    public string displayName;
    public string rarityLabel;
    public int price;

    [Header("위치별 그림")]
    public Sprite listThumbnail;
    public Sprite detailThumbnail;

    [Header("그림에 곱하는 색. 흰색이면 원래 색 그대로다")]
    public Color tint = Color.white;

    [Header("앱 화면. 보관함 분류와 아바타가 입었을 때 그림")]
    public string category;
    public Sprite inventoryThumbnail;
    public Sprite wornSprite;
}
