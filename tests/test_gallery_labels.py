from features.gallery.labels import gallery_label_build


# 주인은 "주인"
def test_owner_label():
    assert gallery_label_build(1, []) == {1: "주인"}


# 나머지는 처음 나온 순서대로 사용자 1, 2 ...
def test_order_by_first_seen():
    assert gallery_label_build(1, [7, 3]) == {1: "주인", 7: "사용자 1", 3: "사용자 2"}


# 작성자 목록에 주인이 끼어 있어도 주인 표시를 지키고 번호는 건너뛰지 않는다
def test_owner_in_author_list_keeps_owner_label():
    labels=gallery_label_build(1, [7, 1, 3, 7])

    assert labels == {1: "주인", 7: "사용자 1", 3: "사용자 2"}
