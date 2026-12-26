# Kelime Odak 7.1.0

Kelime Odak, PDF, EPUB, TXT ve Markdown dosyalarını ekranda kelime kelime gösteren çevrimdışı bir masaüstü okuyucusudur. Manjaro KDE için hazırlanmıştır.

## Kurulum

Proje klasöründe `bash kur.sh` çalıştır. Yükleyici eksik paketleri pacman ile kurar ve KDE menüsüne Kelime Odak kısayolu ekler. Kurulum dizini `~/.local/opt/kelime-odak`. Önceki sürümün uygulama dosyaları güncellenir. Kitaplık ve notlar korunur.

Bağımlılıklar Python 3, PySide6, PyMuPDF, Poppler, Tesseract ve Türkçe ile İngilizce OCR verileridir. Paketler hazırsa kurmadan denemek için `bash baslat.sh` çalıştır.

## Okuma

Dosyayı pencereye bırak veya Ctrl+O ile aç. PDF için dosyayı açmadan önce sayfa aralığını seç. Boşluk tuşuyla başlat veya duraklat. Sol ve sağ oklarla 10 kelime geri veya ileri git.

- **Toplam** metnin baştan sona seçili hız ayarıyla ne kadar süreceğini gösterir.
- **Kalan** ekrandaki kelimeden itibaren hesaplanır. Hız veya konum değişince güncellenir. Oynatma sırasında yeni hız bir sonraki kelimede uygulanır.
- Virgül, noktalı virgül ve iki noktada süre 1,25 katına çıkar. Cümle sonunda 1,65 katına çıkar. Süreler yukarı doğru tam saniyeye yuvarlanır. Molalar, not alma ve sistem gecikmeleri tahmine girmez.
- 2, 5 veya 10 dakikalık odak seansı bitince not ekleyebilirsin. Sonsuz modda metin bitene kadar devam edersin.
- Dipnot ayıklama deneyseldir. Eksik metin fark edersen seçeneği kapatıp dosyayı yeniden aç.

## Veriler ve testler

Konum, notlar, dosya yolları ve tercihler `~/.local/share/kelime-odak/ilerleme.json` içinde tutulur. Yedek almak için uygulama kapalıyken bu dosyayı kopyala. Hata günlüğü `~/.local/state/kelime-odak/hata.log` içindedir.

Testler için `python3 -m unittest -v` çalıştır. İlk GitHub yüklemesi için Git ve GitHub CLI ile `bash github.sh` özel depo, `bash github.sh public` herkese açık depo oluşturur. İkinci argümanla farklı bir depo adı verebilirsin. Betik yalnızca yeni bir depoda çalışır.

## Lisans

Proje kaynak kodu MIT lisanslıdır. Lisans metni LISANS.txt dosyasındadır. Üçüncü taraf araçlar kendi lisanslarına tabidir.

## Okuma ayarları ve planlama

- Sabit ORP açıkken renkli harf aynı yatay konumda kalır. Gruplarda merkeze yakın bir harf seçilir.
- Adaptif hız, yedi karakterden sonraki her harf veya rakam için kelime süresine %6 ekler. Üst sınır %60'tır. Akıllı noktalama bağımsız olarak kapatılabilir.
- 1, 2 veya 3 kelime birlikte gösterilebilir. Grup cümleyi ve sayfa ya da bölüm sınırını aşmaz. Süreler toplanır. Kısaltma tanıma sınırlıdır.
- Bağlam tekrarı açıksa duraklatıp devam ettiğinde üç kelime geriden başlarsın. Ctrl+Sol cümle başına, tekrar basınca önceki cümleye gider.
- Süre planla penceresi kalan metin için 100–650 kelime/dk aralığındaki en düşük uygun hızı bulur. Bitiş tahmini molaları ve tekrarları içermez.
- İstatistikler bugün, son yedi gün ve toplam için aktif süreyi, gösterimi tamamlanan kelimeleri ve ortalama hızı gösterir. Veriler yerel olarak tutulur.
- Çift sütun kutusunu PDF'yi açmadan önce seç. Metin katmanlı, ortadan bölünmüş sayfalar için önce sol, sonra sağ sütun okunur. Karma düzenler, tablolar ve OCR sayfalarında sıra değişebilir.
