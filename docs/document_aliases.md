# D1.1 — Bàn giao document aliases cho citation parser

Ngày thực hiện: **07/11/2026**. Nhánh chung: `feature/week09-dev1-planning`. Trạng thái: **pending_peer_review** bởi Dev 2 + Dev 3.

## Files và nguồn chuẩn

- `data/reference/document_versions.json`: nguồn canonical ID/số hiệu/title/type/date; không sửa trong D1.1 vì audit chưa có bằng chứng cần chỉnh registry.
- `data/reference/document_aliases.json`: artifact `document_aliases_v1`, sinh từ registry; chứa normalization version, hash canonical của registry, metadata văn bản và alias → danh sách ứng viên.
- `evaluation/document_aliases.py`: builder, loader và exact-span resolver cho Dev 2 dùng. Không triển khai citation parser hoặc metrics của Dev 2.
- `scripts/audit_document_metadata.py`: audit doc/corpus/article metadata, sinh alias map và báo cáo bằng cờ `--write`. Mặc định kiểm tra read-only.
- `reports/data/metadata_audit_20261103.md`: giữ tên file theo kế hoạch, header ghi đúng ngày audit 07/11; evidence JSON là `metadata_audit_20261107.json`.

Không tạo schema runtime song song `schemas/models.py` của Dev 3. Đây là định dạng artifact tra cứu, không thay thế ContextPayload/LLMResponse.

## API và sample

```python
from evaluation.document_aliases import load_alias_map, resolve_document_alias

aliases = load_alias_map()

resolve_document_alias("Luật HNGĐ 2014", aliases)
# {"status": "resolved", "normalized_alias": "luat hngd 2014",
#  "document_id": "l_52_2014_qh13", "candidates": ["l_52_2014_qh13"]}

resolve_document_alias("Luật HNGĐ", aliases)
# status="ambiguous", document_id=None, candidates chứa luật 1986/2000/2014

resolve_document_alias("Luật HNGĐ", aliases, year=2000)
# resolved -> l_22_2000_qh10, kể cả văn bản đã hết hiệu lực: đây là tra identity

resolve_document_alias("2019", aliases)
# status="insufficient_context", document_id=None; năm đứng riêng không là citation

resolve_document_alias("52/2014/QH12", aliases)
# status="not_found"; không bỏ authority sai để ép khớp 52/2014/QH13
```

Status gồm `resolved`, `ambiguous`, `not_found`, `insufficient_context`. Chỉ `resolved` có `document_id`; các trạng thái khác giữ candidate IDs để hỏi lại/kiểm ngữ cảnh. Không tự lấy phần tử đầu, luật mới nhất hoặc văn bản đang có hiệu lực.

Resolver nhận **span định danh** mà parser đã tách, không tìm luật trong cả câu văn. `year` là năm ban hành theo issue_date/số hiệu; không lấy năm có hiệu lực làm năm văn bản. `document_type` có thể là Luật/L, Nghị định/NĐ/ND, Nghị quyết/NQ, Thông tư/TT, Thông tư liên tịch/TTLT. Hints sai kiểu hoặc không biết bị ValueError; hint hợp lệ nhưng mâu thuẫn cho `not_found`.

## Định dạng artifact

```json
{
  "version": "document_aliases_v1",
  "normalization": "nfkd_casefold_alnum_v1",
  "registry_canonical_sha256": "<hash>",
  "documents": {"l_52_2014_qh13": {"issue_year": "2014", "effective_from": "2015-01-01", "effective_to": null}},
  "aliases": {
    "luat hngd": {
      "document_ids": ["l_21_lct_hdnn7", "l_22_2000_qh10", "l_52_2014_qh13"],
      "ambiguous": true,
      "requires_identity_context": false,
      "forms": ["Luật HNGĐ", "Luật HNGD"],
      "kinds": ["family_law_short_title"]
    }
  }
}
```

Ví dụ rút gọn, không phải JSON Schema. Consumer nên gọi loader để kiểm artifact thay vì tin mọi JSON cùng hình dạng. Loader so artifact với bản build từ registry hiện tại; stale/tampered mapping bị từ chối.

Normalization: Unicode NFKD, casefold, đ→d, bỏ dấu thanh, chuyển ký tự không phải chữ/số thành khoảng trắng rồi gộp khoảng trắng. Giữ nguyên nhóm chữ/số của số hiệu; không fuzzy-match authority, năm hoặc số văn bản chưa biết. Biến thể bỏ zero đầu chỉ sinh từ số hiệu đã tồn tại (ví dụ 02a/2015 → 2a/2015), không suy ra một văn bản mới.

Alias title, tên viết tắt HNGĐ, type+số hiệu/năm, file_code và canonical ID đều giữ toàn bộ ứng viên khi va chạm. Alias chỉ có năm hoặc loại+năm (ví dụ Luật 2014, NQ 2024) có `requires_identity_context=true`, kể cả nếu chỉ có một ứng viên trong corpus hữu hạn này. Cần tên/số hiệu đủ rõ, không chỉ thêm lại type/year hint cho chính alias yếu đó. Consumer đọc JSON trực tiếp phải tôn trọng flag, không coi singleton year là bằng chứng nhận diện toàn bộ thế giới văn bản.

## Hiệu lực và giới hạn

Registry dùng `effective_date/expiry_date`; metadata trong artifact xuất `effective_from/effective_to`, kèm `source_fields` ghi đúng tên trường gốc. Nếu cả canonical và legacy có giá trị khác nhau, build dừng thay vì tự chọn. Không đổi field trong registry, parser, chunk hoặc index hiện có.

Trạng thái cấp văn bản không đủ quyết định hiệu lực cấp Khoản. `effective_to=null` có thể còn thiếu quan hệ sửa đổi/bãi bỏ. Các cờ `requires_review`/`document_level_only` được giữ lại; alias identity đúng không chứng minh citation thuộc context, citation đúng Gold, claim được hỗ trợ hoặc luật áp dụng đúng tại as_of_date.

Không dùng as_of_date để tự giải alias mơ hồ: câu hỏi lịch sử có thể cần luật cũ. Temporal pre-filter và citation validator là những bước riêng. Không tự sửa source_url hoặc tuyên bố website còn truy cập được từ kiểm tra định dạng URL.

## Chạy và review

```powershell
python scripts/audit_document_metadata.py --write
python scripts/audit_document_metadata.py
python -m pytest test/test_document_aliases.py -q
```

Builder không truy cập mạng hoặc cần lịch sử Git để sinh aliases từ input working tree. Script audit ghi HEAD và snapshot `origin/testing` hiện có để truy nguyên, không fetch/merge tự động. Raw file hashes có thể khác vì CRLF checkout; hash registry canonical dùng JSON sorted keys/compact UTF-8/trailing newline để ổn định. Chỉ regenerate/review khi metadata thay đổi, không sửa artifact bằng tay để vượt check.

Dev 2 review vocabulary/normalization/ambiguous handling và tích hợp parser; Dev 3 review canonical ID và date mapping. Chưa có xác nhận reviewer ở bước bàn giao này.

## Cập nhật 08/11

Alias map được sinh lại từ registry 28 văn bản. Alias thiếu năm như “Nghị định 126” trả insufficient_context kèm candidates (hoặc ambiguous nếu nhiều ứng viên), không trả văn bản không tồn tại. Cần năm rõ ràng để chọn ứng viên; không tự chọn năm mới nhất. Metadata audit đọc provision_periods.json: khoảng chunk phải nằm trong khoảng văn bản, khác nhau chỉ được chấp nhận khi khớp override đúng Điều/Khoản/Điểm/Khoản trích dẫn và đúng ngày kết thúc.

## Cập nhật 05/12: quy tắc v2 cho Corpus v3 (FR2.2 phương án a)

Dev 5 làm thay Dev 1 để FR2.2 chạy được trên Corpus v3. **Nhờ Dev 1 review.**

**Bảng mới**
- `data/reference/document_aliases_v3.json` (`version = document_aliases_v2`) sinh từ `data/chunking_output_v3/document_versions_v3.json`. Đây là danh mục 592 văn bản của bản phát hành `corpus_20261204_4ae872b21b54`, có cùng `document_versions_sha256`.
- Bảng v1 (`document_aliases.json`, 28 văn bản) không đổi; test đối chiếu từng byte vẫn qua.
- `load_alias_map` dựng lại bảng theo `version` ghi trong file, nên mỗi bảng được kiểm theo đúng quy tắc đã sinh ra nó.

**Quy tắc v2 khác v1** (`evaluation/document_aliases.py`, docstring của `build_alias_map`)
- Nhận 11 loại văn bản mới: Bộ luật, Hiến pháp, Pháp lệnh, Sắc lệnh, Quyết định, Nghị quyết liên tịch, Văn bản hợp nhất, Án lệ, Điều ước quốc tế, Công ước, Nghị định thư.
- Dùng `doc_key` thay `file_code`, vì danh mục v3 không có `file_code`.
- 23 văn bản không số ("Không số", "Khongso", "Khongso01") không có bí danh theo số hiệu và được phép trùng chuỗi giữ chỗ.
- Bí danh mạnh phải có ít nhất một chữ cái. Bỏ các dạng chỉ có số như "25" (mã Sắc lệnh số 25) hay "3/2016": bộ trích FR2.2 dò bí danh như chuỗi con, nên những dạng này sẽ khớp với tuổi và ngày tháng.
- Tiêu đề không mở đầu bằng tên loại thì được thêm tên loại vào trước: "Căn cước" thành "Luật Căn cước", "Đăng ký hộ tịch" thành "Nghị định Đăng ký hộ tịch". Điều ước giữ nguyên tiêu đề.
- Mỗi tiêu đề còn được tính thêm hai dạng: bỏ "số Không số", và bỏ số hiệu ("Bộ luật Dân sự số 33/2005/QH11" thành "Bộ luật Dân sự"). Ngoài dạng "<tên> năm <năm>" có thêm "<tên> <năm>".
- Một dạng chỉ còn tên loại ("Án lệ", "Hiến pháp") không thành bí danh.
- Viết tắt BLDS, BLTTDS, BLHS. "Bộ luật Dân sự" và "BLDS" mơ hồ giữa 3 bản 1995/2005/2015, giống "Luật HNGĐ".
- Ngày tháng:
  - VBHN được có ngày hiệu lực trước ngày hợp nhất (22 văn bản), vì hiệu lực là của văn bản được hợp nhất.
  - Số LPQT của điều ước được mang năm công bố, khác năm ký (2 văn bản).
  - Lỗi ngày khác vẫn làm build dừng, trừ các dòng ghi trong `SOURCE_REVIEW_V2`. Các dòng này mang cờ `source_review` trong bảng. Khi danh mục đã sửa mà cờ vẫn còn thì build cũng dừng.

**Đề xuất sửa danh mục: cần Dev 1 đối chiếu văn bản gốc.** Danh mục v3 gắn với hash của bản phát hành nên chưa sửa. Sửa xong thì sinh lại bảng và bỏ cờ tương ứng.
1. `1122000ttbtc` (`112/2000/TT-BTC`): ngày ban hành 2000-11-21 nhưng hiệu lực 2000-05-05.
2. `163qdbtp` (`163/QĐ-BTP`): ngày ban hành 2026-01-16 nhưng hiệu lực 2026-01-15.
3. Mã loại của Bộ luật không thống nhất: `44lctn` (BLDS 1995), `bl_91_2015_qh13` (BLDS 2015) và `bl_92_2015_qh13` (BLTTDS 2015) ghi `Luật`; `332005qh11`, `242004qh11`, `1002015qh13` ghi `Bộ luật`. Gợi ý loại "Bộ luật" vì thế sẽ bỏ sót 3 văn bản đầu.
4. Tiêu đề thiếu tên văn bản: `262023qh15` là "Căn cước" (đề xuất "Luật Căn cước"), `nd_83_1998_nd_cp` là "Đăng ký hộ tịch".
5. Số hiệu giữ chỗ: TL ghi nhận "2 văn bản Không số trùng". Thực tế đó là 2 nhóm sau khi chuẩn hóa: 18 dòng "Khongso" và 4 dòng "Không số", cộng `khongso01`. Không có văn bản nào bị nhập hai lần. Đề xuất thống nhất một chuỗi giữ chỗ.

**Chạy**

```powershell
python scripts/build_document_aliases.py --registry data/chunking_output_v3/document_versions_v3.json --output data/reference/document_aliases_v3.json --check
python -m pytest test/test_document_aliases.py test/test_document_aliases_v2.py -q
```
