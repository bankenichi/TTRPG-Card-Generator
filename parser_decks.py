def enrich_deck(item, type_map=None):
    """
    Specific parsing and enrichment for Decks and Cards.
    """
    # Earthy brown theme for cards and decks
    item['primary_color'] = "#5D4037"
    item['bg_color'] = "#EFEBE9"
    item['rarity_badge'] = ""
    
    d_type = str(item.get('_data_type', 'Deck')).title()
    # A card says which deck it belongs to: several decks have a Balance, a Comet or a Donjon.
    item['meta_left'] = str(item.get('set') or '').strip() if d_type == 'Card' and str(item.get('set') or '').strip() else d_type
    
    return item