def shelf_position(index, boxes_per_shelf, shelves_per_bay):
    if index < 0 or boxes_per_shelf < 1 or shelves_per_bay < 1:
        return [0, 0, 0]
    shelf, slot = divmod(index, boxes_per_shelf)
    bay, shelf = divmod(shelf, shelves_per_bay)
    return [bay + 1, shelf + 1, slot + 1]
