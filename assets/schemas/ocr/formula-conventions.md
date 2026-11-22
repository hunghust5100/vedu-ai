# Quy ước ghi công thức (dùng chung cho gold và prompt)

Mọi ký hiệu toán, lý, hóa đều ghi bằng LaTeX trong `$...$` (công thức đứng riêng một dòng: `$$...$$` hoặc block `math`).
KHÔNG dùng ký tự Unicode thay công thức: không chỉ số dưới/trên (₂ ³ ⁺ ⁻), không `°`, không chữ Hy Lạp (α π σ Δ),
không ký hiệu phép toán (× ÷ ± − ≤ ≥ ≠ ≈ √ ∞ → ⇌ ·) nằm ngoài `$...$`. Công thức phải hiển thị được bằng KaTeX.

## Chép đúng bản in
- Chép đúng những gì đề in, kể cả lỗi của tác giả (VD đề in `10 Pa⁵` → `$10\ \mathrm{Pa^5}$`; đề in `300C` không có dấu độ → giữ `300C`). Không tự sửa cho đúng.
- Đề dùng số 0 nhỏ phía trên làm dấu độ (`30⁰C`) → ghi `^\circ`.

## Toán, lý
- Biến, biểu thức: `$x^2+1$`, `$m_0$`, `$f'(x)$`, `$(0;+\infty)$`, `$-2$`, `$\Delta t$`.
- Phân số `\dfrac`; số thập phân dấu phẩy viết `{,}` (VD `$13{,}75$`); số có dấu cách hàng nghìn viết `\,` (VD `$3\,359{,}8$`).
- Ký hiệu phép toán, quan hệ, mũi tên: `$\times$`, `$\pm$`, `$\leq$`, `$\neq$`, `$\approx$`, `$\Rightarrow$`, `$\rightarrow$`.
  Mũi tên chỉ thứ tự trong câu chữ (VD `(3) → (2) → (1)`) cũng ghi `$\rightarrow$`.
- Chữ Hy Lạp dùng làm ký hiệu: `$\alpha$`, `$\pi$`, `$\sigma$`, `$\beta$`, `$\delta$`, `$\lambda$`, `$\Omega$`...

## Đơn vị, nhiệt độ, góc
- Nhiệt độ: cả số và đơn vị trong một công thức: `$100^\circ\mathrm{C}$`, `$-10^\circ\mathrm{C}$`, `$23{,}5^\circ\mathrm{C}$`.
  Đơn vị đứng một mình: `($^\circ\mathrm{C}$)`, `$t\,(^\circ\mathrm{C})$`. Khoảng nhiệt độ: `$50$–$60^\circ\mathrm{C}$`.
- Góc, độ cồn: `$90^\circ$`, `$96^\circ$`; ký hiệu `t°` (đun nóng) → `$t^\circ$`.
- Đơn vị có số mũ hoặc ký hiệu đặc biệt: đặt cả số và đơn vị trong một công thức, đơn vị dùng `\mathrm{}`:
  `$336\ \mathrm{m^3}$`, `$3\,359{,}8\ \mathrm{km^2}$`, `$\mathrm{cm^3}$`, `$\mathrm{kJ/kg^\circ C}$`.
  Chữ tiếng Việt không đưa vào công thức: `$2\,595$ người/$\mathrm{km^2}$`.
- Đơn vị và số KHÔNG có ký hiệu toán (kg, m, s, mL, atm, ppm, `400`) giữ là chữ thường, không bắt buộc đưa vào `$...$`.

## Hóa học
- Công thức chất, ion, nhóm chức có chỉ số, điện tích, liên kết `−`/`=`, dấu `·`: viết thẳng trong `\mathrm{}`:
  `$\mathrm{CO_2}$`, `$\mathrm{NH_4^+}$`, `$\mathrm{Fe^{3+}}$`, `$\mathrm{[Co(OH_2)_6]^{2+}}$`, `$\mathrm{(C_6H_{10}O_5)_n}$`,
  `$\mathrm{K_2SO_4\cdot Al_2(SO_4)_3\cdot 24H_2O}$`, `$\mathrm{CH_3-CH_2-Cl}$`, `$\mathrm{CH_2=CH_2}$`, `$\mathrm{-OH}$`,
  `$\mathrm{H^+(aq)}$`, `$\mathrm{Zn^{2+}/Zn}$`, `$\mathrm{AgNO_3/NH_3}$`.
- Công thức không có chỉ số / điện tích / liên kết (HCl, NaCl, NaOH, Fe, Ne) giữ là chữ thường.
- Cấu hình electron: `$1s^2 2s^2 2p^6$` (đề in sai như `1s²²s²²p⁶` thì chép đúng bản in: `$1s^{22}s^{22}p^6$`).
- Phương trình phản ứng: `$\mathrm{2SO_2 + O_2 \rightleftharpoons 2SO_3}$`; điều kiện trên mũi tên `\xrightarrow{t^\circ}`.
- Chất trong ngoặc ghi chú tiếng Việt: chỉ phần công thức vào `$...$`: `($\mathrm{NH_4NO_3}$)`.

## Không phải công thức (giữ nguyên)
- Số chú thích cuối trang trong văn bản (VD `Sultan²`, `Nguyễn Đình Thi³` ở đề Ngữ văn).
- Dấu gạch nối, gạch ngang trong câu chữ (`–`, `-`) và gạch đầu dòng (`•`).
- Mô tả hình (`alt`) do người/model viết, không phải chữ in trên đề.
