using System.Collections.Generic;
using UnityEngine;

[CreateAssetMenu(menuName = "Tracky/뽑기 목록")]
public class ShopCatalog : ScriptableObject
{
    public string title;
    public string currency;
    public List<ShopItem> items = new List<ShopItem>();
}
