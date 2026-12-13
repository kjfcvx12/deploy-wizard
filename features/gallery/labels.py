# 공개 화면의 표시 이름 - 주인은 "주인", 나머지는 목록 안에서 처음 나온 순서대로 "사용자 N" (이메일·이름은 쓰지 않는다)
def gallery_label_build(owner_u_id:int, author_u_ids:list[int]) -> dict[int, str]:
    labels={owner_u_id: "주인"}
    number=0

    for u_id in author_u_ids:
        if u_id in labels:
            continue

        number+=1
        labels[u_id]=f"사용자 {number}"

    return labels
