# SE 4458 · Kurulum ve 7 dakikalık demo

## Projeyi nasıl anlatabilirsin?

Bir müşteri siparişi JSON dosyası olarak sisteme geliyor. S3 dosyayı saklıyor. EventBridge, yalnızca gelen sipariş kovasındaki `orders/` altında bulunan ve adı `.json` ile biten dosyaları seçiyor. Step Functions işleri sıraya koyuyor. Her Lambda tek bir işi yapıyor. Ürün fiyatı, stok ve müşteri uygunluğu DynamoDB’den okunuyor.

Örneğin T05 dosyasında iki monitör ve bir klavye var. Ürünlerin toplamı 600 dolar. 500 dolar sınırı aşıldığı için yüzde 10 indirim uygulanıyor. Ekspres kargoyla ödenecek tutar 600 − 60 + 15 = **555 dolar**. Tam 500 dolar olan T09 siparişinde indirim yok.

## Canlı testte ne oldu?

Frankfurt’taki **se4458-orders** kurulumu 11 senaryoyu geçti. 10 yükleme yaptık. Aynı siparişi iki kez gönderdiğimiz için raporda 9 ayrı sipariş var. Beş sipariş onaylandı, dördü reddedildi. Rapor 1.805,00 dolar simülasyon geliri gösteriyor. Gerçek bir karttan para çekilmedi.

- **CloudFormation → se4458-orders → Outputs** bölümünde Incoming sipariş kovasını, Reports rapor kovasını, Data ise tabloyu gösterir.
- **Step Functions → se4458-orders-Order** altında dört OrderRejected sonucu beklenen iş kararlarıdır. T06 geçici ödeme hatasından sonra başarıya ulaşır. T08 tekrar gönderim olduğu için Duplicate ignored adımında biter.
- **DynamoDB → Explore items** ekranında ORDER#ORD-1005 için META, iki ITEM ve bir CAPTURE satırını karşılaştır. CAPTURE içindeki 55500 değeri senttir.
- **Step Functions → se4458-orders-Report** altında zamanlayıcının başlattığı çalışmayı aç. S3’te Reports kovası içindeki `reports/2026-12-27/2026-12-27T09-54-27.209+00-00.json` raporunu göster.
- Zamanlayıcı testten sonra kapatıldı. Video için EventBridge Scheduler → Schedules altında se4458-orders-Timer ile başlayan zamanlayıcıyı açabilirsin. Raporu gördüğünde tekrar kapat. S3 sipariş kuralı açık kaldığı için dosya yüklemek yeni bir çalışma başlatır.

[Canlı test çıktısı](aws-results.txt) · [Kayıtlı rapor](s3-report.json)

## AWS kurulumu

Bu adımlar gerçek AWS kaynakları oluşturur ve ücret doğurabilir. Ödev için ayrı bir hesap veya izinli laboratuvar kullan. Şifre, anahtar ve MFA kodunu paylaşma.

Mevcut kurulumu incelerken yeniden kurulum yapma. Frankfurt bölgesinde CloudFormation → Stacks → se4458-orders → Outputs ekranı kaynakları gösterir. Aşağıdaki kurulum adımları yeni bir ortam içindir.

CloudShell’de hesap kontrolünü açmak için şu komutları çalıştır. İstendiğinde kişisel AWS konsolunun sağ üstünde gördüğün 12 haneli hesap numarasını gir. Betik her çalıştırıldığında bu değer ile oturumun hesabını karşılaştırır.

```sh
export AWS_REGION=eu-central-1
printf 'Kişisel AWS hesap numaran > '
read -r EXPECTED_ACCOUNT_ID
export EXPECTED_ACCOUNT_ID
```

1. AWS konsolunda **Frankfurt (eu-central-1)** bölgesini seç. CloudFormation → Create stack → With new resources → Upload a template file bölümünden `template.json` dosyasını yükle.
2. Stack adı olarak `se4458-orders` yaz. ScheduleState başlangıçta DISABLED kalsın. Normal hesapta ExistingRoleArn boş kalır. Ders laboratuvarında dört hizmete de yetki veren bir rol sağlanmışsa onun ARN değerini kullan. Kısıtlı bir LabRole her hesapta çalışmayabilir.
3. Yetkileri incele ve oluşturmayı başlat. CREATE_COMPLETE sonrasında Outputs sekmesinden Incoming, Reports ve Data kaynaklarını bul. S3 bildirimlerinin etkinleşmesi için yaklaşık beş dakika bekle.
4. Otomatik test için temiz kurulumda önce başka sipariş yükleme. AWS CLI oturumu açık olan terminalde proje dizininden `python3 tools/aws_demo.py test` çalıştır. Alternatif olarak proje ZIP’ini AWS CloudShell’e yükleyip `unzip se4458-orders.zip -d se4458-orders` ve `cd se4458-orders` komutlarını kullan. Test komutu raporu beklerken terminali açık bırak. Sonunda zamanlayıcının kapalı olduğunu kontrol et.
5. Elle denemek için Incoming kovasında `orders` klasörü oluştur ve örnek dosyayı bu klasöre yükle. Aynı ID’leri daha önce test ettiysen yeni bir sipariş için JSON içindeki orderId değerini değiştir. Testte kullanılan hesaplamalar temiz veritabanı içindir.

## Mevcut kurulumla prova

Testlerde kullanılan numaralar veritabanına kaydedildi. Aynı dosyaları tekrar gönderirsen sistem eski numaraları tanır. Yerel bilgisayarında `python3 tools/demo_files.py` çalıştırarak her prova için altı yeni dosya üretebilirsin. Bu işlem AWS’ye bağlanmaz. Dosyalar `demo-files` altında ayrı bir klasöre çıkar.

| Sırayla yükle | Ekranda beklenen sonuç |
|---|---|
| 01-cart.json | İki ürün, 555 dolar. P100 iki, P200 bir adet azalır. |
| 02-duplicate.json | Dosya adı farklıdır ama orderId aynıdır. Stok ve gelir değişmez. |
| 03-blocked.json | Müşteri uygun olmadığı için sipariş reddedilir. |
| 04-retry.json | İlk ödeme denemesi başarısız olur. İkinci denemede 250 dolarlık sipariş onaylanır. |
| 05-declined.json | Kalıcı ödeme reddi nedeniyle tahsilat oluşmaz. |
| 06-notification.json | Sipariş onaylanır. Bildirim üç deneme sonrasında DEFERRED olarak kaydedilir. |

İlk dosyanın işlemi bitince ikinciyi yükle. Stok yeterliyse bu altı dosya toplamda beş farklı sipariş, üç onay, iki ret ve 1.055 dolar ek simülasyon geliri üretir. Testlerden sonra aynı UTC günü içinde yapılan bir provanın sonuçları önceki rapora eklenir.

## Ekran kaydı akışı

| Süre | Ekran ve anlatım |
|---|---|
| 0:00–0:50 | README diyagramını aç. S3’ten gelen sipariş ile zamanlanmış raporun farklı kaynaklardan başladığını anlat. Lambda listesindeki 7 sipariş, 2 rapor ve 1 ilk veri yükleme fonksiyonunu göster. |
| 0:50–1:30 | DynamoDB → Explore items ekranında CUSTOMER, PRODUCT ve ORDER kayıtlarını göster. P100 fiyatının 25000 sent olduğunu açıkla. Zamanlayıcıyı açarak rapor için süre başlat. |
| 1:30–2:40 | S3’e yeni ID ile T05 yükle. Step Functions → Order → Executions üzerinden otomatik başlayan çalışmayı aç. Parallel ile müşteri ve ürün kontrolünü, Map ile iki ürünü, Choice ile kararı göster. |
| 2:40–3:30 | DynamoDB’de aynı ORDER bölümündeki META, ITEM ve CAPTURE satırlarını aç. 555 doları ve stok düşüşünü göster. Aynı siparişi yeniden yükle, Duplicate ignored sonucunu ve sabit kalan stoku karşılaştır. |
| 3:30–4:30 | T04 ve T07 örneklerini aç. OrderRejected iş kararını göster. T06 geçmişinde ilk TemporaryPayment hatasını, yeniden denemeyi ve başarılı sonucu göster. CloudWatch’tan ilgili Lambda logunu aç. |
| 4:30–5:25 | extra-deferred örneğinde ödeme bir kez tamamlanırken bildirimin tekrar denendiğini ve DEFERRED durumuna geçtiğini göster. Son bir ürünü iki kişi almak istediğinde koşullu işlemi yalnızca birinin tamamlayabileceğini açıkla. |
| 5:25–6:30 | Scheduler → Schedules ve Report akışının girişindeki scheduler değerini göster. Reports kovasında reports/tarih klasöründeki JSON dosyasını aç. UTC gün başından itibaren onay, ret ve geliri açıkla. İlk tetikleme henüz olmadıysa çalışmayı bekle. |
| 6:30–7:00 | Standard seçimini işlem geçmişiyle gerekçelendir. Saatte 100 bin siparişin saniyede ortalama 28 sipariş ettiğini, ani yükü SQS ile dengeleyebileceğini söyle. Zamanlayıcıyı kapat. |

## Muhtemel sorular

- **Aynı dosyayı iki kez yüklersem ne olur?** Sipariş numarası kontrol edilir. İki çalışmanın aynı anda başlaması durumunda da yalnızca bir işlem sipariş başlığını ve ödeme kaydını oluşturabilir.
- **Ödeme başarılı olursa stok neden eksiye düşmüyor?** Payment yalnızca onay simülasyonu yapar. Tahsilat kaydı, stok ve sipariş aynı DynamoDB işlemiyle yazılır. Yeterli stok kalmazsa işlem iptal edilir. Gerçek bir banka kullanılsaydı ayrıca iadeyi ve ödeme mutabakatını yönetmek gerekirdi.
- **Rapor neden toplam yükleme sayısından düşük olabilir?** Tekrarlanan siparişler ikinci kez sayılmaz. Rapor UTC gününün başlangıcından oluşturulduğu ana kadar tamamlanan kararları kapsar.
- **Sonradan ürün fiyatı değişirse ne olur?** Satın alma anındaki birim fiyat ITEM satırında, ödenen tutar META satırında saklanır.

## Teslim ve temizlik

Videoda hesap kimliği, şifre, erişim anahtarı veya MFA kodu gösterme. GitHub deposuna sadece proje dosyalarını koy. Videoyu ayrı bir paylaşım servisine yükle. Öğretim görevlisinin iki bağlantıya da erişebildiğini kontrol et. Kayıt bittikten sonra Scheduler’ı kapat. Kanıtları sakladıktan sonra yalnızca bu ödev için oluşturduğun iki kovayı tüm sürümleriyle boşalt ve gereksiz stack’i kaldır. Silinen veriler geri gelmeyebilir.
