# 修士論文 参考文献マスター一覧（一次情報URL・精査結果・引用箇所）

作成・確認日：2026年12月16日

本ドキュメントは，修士論文におけるすべての参考文献・技術資料を一元管理するための統合資料であり，以下の3区分（計59件）を収録する．

1. **既存の引用文献（全35件）**：`backmatter/references.tex` に現在登録されている文献の書誌情報，一次情報URL / DOI，ローカル保存ファイル対応，および書誌更新の推奨事項．
2. **新規追加文献・資料（全20件）**：`参考文献/引用情報.txt` に統合した論文16件・規格1件・製品仕様3件の一次情報URL，精読に基づく知見，および本論文での推奨引用箇所．
3. **補足推奨の製品仕様・標準規格（4件）**：本文中の数値・仕様の根拠として追加を推奨する一次資料URL．

---

## 0. 既存引用文献の検証で見つかった書誌アップデート推奨事項

既存の35件を検証した結果，以下の2件について正式刊行版または公式DOIへの更新・補足を推奨する．

* **`[31] Adhikari2025`（正式査読誌への更新推奨）**
  * 現在：`arXiv:2509.20318, 2025`（https://doi.org/10.48550/arXiv.2509.20318）
  * 調査結果：査読付き学術誌 ***Electronics*, vol. 15, no. 5, article 1026, 2026** として正式刊行済み．
  * 正式版一次URL：https://doi.org/10.3390/electronics15051026
* **`[30] Cunha2021`（ページ番号・IEEE公式DOIの補足可能）**
  * 現在：CVF Open Access URLのみ記載（ページ番号なし）．
  * 調査結果：*Proc. IEEE/CVF CVPRW*, **pp. 2438–2446**, 2021，公式DOI：https://doi.org/10.1109/CVPRW53098.2021.00276

---

## 1. 既存の引用文献一覧（`backmatter/references.tex`：全35件）

| 番号 | Bibキー | 著者・年・タイトル・出典 | 一次情報URL / DOI | ローカル保存ファイル（`参考文献/`） | 主な引用章 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `[1]` | `MAFF2024` | 農林水産省, 「全国の野生鳥獣による農作物被害状況について（令和6年度）」 | https://www.maff.go.jp/j/seisan/tyozyu/higai/hogai_zyoukyou/index.html | `農作物被害状況：農林水産省.html` | 1章, 2章 |
| `[2]` | `Beery2019` | S. Beery, D. Morris, and S. Yang (2019), *"Efficient Pipeline for Camera Trap Image Review,"* arXiv:1907.06772. | https://doi.org/10.48550/arXiv.1907.06772<br>（arXiv: https://arxiv.org/abs/1907.06772） | `EfficientPipeline.pdf` | 1〜4章 |
| `[3]` | `IEICE2020` | H. Saito et al. (2020), *"Battery-Powered Wild Animal Detection Nodes with Deep Learning,"* IEICE Trans. Commun., E103-B(12), 1394–1402. | https://doi.org/10.1587/transcom.2020SEP0004 | `2020_IEICE_Trans_Saito.pdf` | 1〜4章 |
| `[4]` | `Sato2022` | R. Sato, H. Saito, Y. Tomioka, and Y. Kohira (2022), *"Energy Reduction Methods for Wild Animal Detection Devices,"* IEEE Access, 10, 24149–24161. | https://doi.org/10.1109/ACCESS.2022.3155242 | `Energy_Reduction_Methods_for_Wild_Animal_Detection_Devices.pdf` | 1, 2, 4, 5章 |
| `[5]` | `BeeryMegaDetector` | S. Beery (2022), *"The MegaDetector: Large-Scale Deployment of Computer Vision for Conservation and Biodiversity Monitoring,"* in *AI for Social Impact*. | https://ai4sibook.org/ | `MegaDetector.pdf` | 2〜4章 |
| `[6]` | `Welbourne2016` | D. J. Welbourne et al. (2016), *"How do passive infrared triggered camera traps operate and why does it matter?..."* Remote Sens. Ecol. Conserv., 2(2), 77–83. | https://doi.org/10.1002/rse2.20 | `Remote Sens Ecol Conserv - 2016 - Welbourne - ...pdf` | 3章 |
| `[7]` | `PanasonicPIR` | Panasonic Electric Works, *"PIR Motion Sensor PaPIRs VZ series, EKMC4600800K, Reference Specification,"* rev. 2.1. | https://industrial.panasonic.com/cdbs/www-data/pdf/EWA0000/ast-ind-384882.pdf | （オンライン一次仕様書） | 3章 |
| `[8]` | `PanasonicPIRAnalog` | Panasonic Industry, *"PIR Motion Sensor PaPIRs+, EKMC2606812K, Reference Specification."* | https://industrial.panasonic.com/cdbs/www-data/pdf/EWA0000/ast-ind-370574.pdf | （オンライン一次仕様書） | 3章, 5章 |
| `[9]` | `Redmon2016` | J. Redmon, S. Divvala, R. Girshick, and A. Farhadi (2016), *"You Only Look Once: Unified, Real-Time Object Detection,"* IEEE CVPR, 779–788. | https://doi.org/10.1109/CVPR.2016.91 | `Redmon_You_Only_Look_CVPR_2016_paper.pdf` | 3章 |
| `[10]` | `UltralyticsYOLOv8` | Ultralytics, *"Explore Ultralytics YOLOv8."* | https://docs.ultralytics.com/models/yolov8/ | （オンライン公式ドキュメント） | 3章, 5章 |
| `[11]` | `MegaDetectorDocs` | MegaDetector project, *"MegaDetector."* | https://github.com/agentmorris/MegaDetector | （公式リポジトリ） | 3章 |
| `[12]` | `SpeciesNetDocs` | Google, *"Camera Trap AI (SpeciesNet)."* | https://github.com/google/cameratrapai | （公式リポジトリ） | 3章, 5章 |
| `[13]` | `Rajmohan2026` | P. P. Rajmohan et al. (2026), *"AI and computer vision for wildlife identification in camera trap images: Fine-tuning SpeciesNet outperforms local models..."* Sci. Total Environ., 1042, 181926. | https://doi.org/10.1016/j.scitotenv.2026.181926 | `1-s2.0-S0048969726005905-main.pdf` | 3〜6章 |
| `[14]` | `ESP32S3` | Espressif Systems, *"ESP32-S3 Series Datasheet,"* version 2.2. | https://www.espressif.com/sites/default/files/documentation/esp32-s3_datasheet_en.pdf | （オンライン一次データシート） | 3章 |
| `[15]` | `XIAOESP32S3` | Seeed Studio, *"Getting Started with Seeed Studio XIAO ESP32S3 Series."* | https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/ | （オンライン公式Wiki） | 3章, 5章 |
| `[16]` | `PIC16LF18313` | Microchip Technology, *"PIC16(L)F18313/18323 Data Sheet,"* DS40001799F. | https://ww1.microchip.com/downloads/en/DeviceDoc/40001799F.pdf | （オンライン一次データシート） | 3章, 5章 |
| `[17]` | `RaspberryPi4` | Raspberry Pi, *"Raspberry Pi 4 Model B specifications."* | https://www.raspberrypi.com/products/raspberry-pi-4-model-b/specifications/ | （オンライン公式仕様） | 3章 |
| `[18]` | `RaspberryPiOS` | Raspberry Pi, *"Raspberry Pi OS,"* Raspberry Pi Documentation. | https://www.raspberrypi.com/documentation/computers/os.html | （オンライン公式ドキュメント） | 3章 |
| `[19]` | `Tian2021` | L. Tian et al. (2021), *"Wi-Fi HaLow for the Internet of Things: An Up-to-date Survey on IEEE 802.11ah Research,"* J. Netw. Comput. Appl., 182, 103036. | https://doi.org/10.1016/j.jnca.2021.103036 | `jnl-tian2021a.pdf` | 3章 |
| `[20]` | `HaLowOverview` | Morse Micro, *"Morse Micro SoCs,"* Wi-Fi HaLow overview and FAQ. | https://www.morsemicro.com/products/chips | （オンライン製品資料） | 3章 |
| `[21]` | `HaLowMM6108` | Morse Micro, *"MM6108 Wi-Fi HaLow SoC."* | https://www.morsemicro.com/products/chips/mm6108 | （オンライン製品資料） | 3章 |
| `[22]` | `Maudet2023` | S. Maudet, G. Andrieux, R. Chevillon, and J.-F. Diouris (2023), *"Practical evaluation of Wi-Fi HaLow performance,"* Internet of Things, 24, 100957. | https://doi.org/10.1016/j.iot.2023.100957 | `1-s2.0-S2542660523002809-main.pdf` | 3章, 5章 |
| `[23]` | `Norouzzadeh2018` | M. S. Norouzzadeh et al. (2018), *"Automatically identifying, counting, and describing wild animals in camera-trap images with deep learning,"* PNAS, 115(25), E5716–E5725. | https://doi.org/10.1073/pnas.1719367115 | `norouzzadeh-et-al-2018-...pdf` | 4章 |
| `[24]` | `Tabak2019` | M. A. Tabak et al. (2019), *"Machine learning to classify animal species in camera trap images: Applications in ecology,"* Methods Ecol. Evol., 10(4), 585–590. | https://doi.org/10.1111/2041-210X.13120 | `Methods Ecol Evol - 2018 - Tabak - ...pdf` | 4章 |
| `[25]` | `Fennell2022` | M. Fennell, C. Beirne, and A. C. Burton (2022), *"Use of object detection in camera trap image identification..."* Glob. Ecol. Conserv., 35, e02104. | https://doi.org/10.1016/j.gecco.2022.e02104 | `1-s2.0-S2351989422001068-main.pdf` | 4章 |
| `[26]` | `Whytock2023` | R. C. Whytock et al. (2023), *"Real-time alerts from AI-enabled camera traps using the Iridium satellite network..."* Methods Ecol. Evol., 14(3), 867–874. | https://doi.org/10.1111/2041-210X.14036 | `Methods Ecol Evol - 2023 - Whytock - ...pdf` | 4章 |
| `[27]` | `Patkar2025` | A. Patkar, P. Hole, and L. Salvi (2025), *"Real-Time Wildlife Intrusion Detection System Using IoT and YOLOv8,"* J. Smart Sens. Comput., 1(2), 25209. | https://doi.org/10.64189/ssc.25209 | `SSC_25209.pdf` | 4章 |
| `[28]` | `Zualkernan2020` | I. A. Zualkernan et al. (2020), *"Towards an IoT-based Deep Learning Architecture for Camera Trap Image Classification,"* IEEE GCAIoT, 1–6. | https://doi.org/10.1109/GCAIoT51063.2020.9345858 | `Towards_an_IoT-based_Deep_Learning_Architecture...pdf` | 4章 |
| `[29]` | `Zualkernan2022` | I. Zualkernan et al. (2022), *"An IoT System Using Deep Learning to Classify Camera Trap Images on the Edge,"* Computers, 11(1), 13. | https://doi.org/10.3390/computers11010013 | `computers-11-00013.pdf` | 4章 |
| `[30]` | `Cunha2021` | F. Cunha, E. M. dos Santos, R. Barreto, and J. G. Colonna (2021), *"Filtering Empty Camera Trap Images in Embedded Systems,"* IEEE/CVF CVPRW, 2438–2446. | CVF: https://openaccess.thecvf.com/content/CVPR2021W/AgriVision/html/Cunha_Filtering_Empty_Camera_Trap_Images_in_Embedded_Systems_CVPRW_2021_paper.html<br>DOI: https://doi.org/10.1109/CVPRW53098.2021.00276 | `Cunha_Filtering_Empty_Camera_Trap_Images...pdf` | 4章 |
| `[31]` | `Adhikari2025` | B. Adhikari et al. (2025/2026), *"A Comprehensive Evaluation of YOLO-Based Deer Detection Performance on Edge Devices,"* arXiv:2509.20318 / *Electronics*, 15(5), 1026 (2026). | arXiv: https://doi.org/10.48550/arXiv.2509.20318<br>**刊行版DOI**: https://doi.org/10.3390/electronics15051026 | `2509.20318v2 (1).pdf` | 4章, 5章 |
| `[32]` | `Monburinon2019` | N. Monburinon et al. (2019), *"A Novel Hierarchical Edge Computing Solution Based on Deep Learning for Distributed Image Recognition in IoT Systems,"* IEEE InCIT, 294–299. | https://doi.org/10.1109/INCIT.2019.8912138 | `A_Novel_Hierarchical_Edge_Computing_Solution...pdf` | 4章 |
| `[33]` | `Velasco2024` | D. Velasco-Montero et al. (2024), *"Reliable and efficient integration of AI into camera traps for smart wildlife monitoring based on continual learning,"* Ecol. Inform., 83, 102815. | https://doi.org/10.1016/j.ecoinf.2024.102815 | `1-s2.0-S1574954124003571-main.pdf` | 4章 |
| `[34]` | `Computers2025` | M. A. Rahman, S. Giordano, and M. Pagano (2025), *"Smart Wildlife Monitoring: Real-Time Hybrid Tracking Using Kalman Filter and Local Binary Similarity Matching on Edge Network,"* Computers, 14(8), 307. | https://doi.org/10.3390/computers14080307 | `computers-14-00307-v2.pdf` | 4章 |
| `[35]` | `GSITiles` | 国土地理院, 「地理院タイル一覧」 | https://maps.gsi.go.jp/development/ichiran.html | （オンライン公式ページ） | 5章 |

---

## 2. 新規追加文献・資料の一覧と引用案（`参考文献/引用情報.txt`：全20件）

### 2.1 カメラトラップの基礎・運用課題・クラウド管理基盤

1. **Burton et al. (2015)**
   * **書誌**：A. C. Burton et al., *"REVIEW: Wildlife camera trapping: a review and recommendations for linking surveys to ecological processes,"* *Journal of Applied Ecology*, vol. 52, no. 3, pp. 675–685, 2015.
   * **一次情報URL**：https://doi.org/10.1111/1365-2664.12432
   * **ローカル保存**：`Journal of Applied Ecology - 2015 - Burton - REVIEW  Wildlife camera trapping  a review and recommendations for linking.pdf`
   * **精査知見と推奨引用箇所**：266件の調査レビューから「不完全な検出（imperfect detection）」とカメラ機種・感度・設置高等の設定差が検出率を左右することを指摘．**1.1節 / 3.1節**（カメラ調査の普及と検知条件依存），**6.8.4節**（市販カメラと自作カメラの機種・条件差を区別する根拠）に有効．

2. **Newey et al. (2015)**
   * **書誌**：S. Newey et al., *"Limitations of recreational camera traps for wildlife management and conservation research: A practitioner's perspective,"* *Ambio*, vol. 44, no. 4, pp. 624–635, 2015.
   * **一次情報URL**：https://doi.org/10.1007/s13280-015-0713-1
   * **ローカル保存**：`10.1007_s13280-015-0713-1-citation.ris`
   * **精査知見と推奨引用箇所**：普及帯トレイルカメラの長期運用における誤トリガ（空撮影）の多発，検知漏れ，電池の早期消耗，SD容量逼迫および膨大な画像整理負担を指摘．**1.2節 / 2.2節 / 3.1.4節**（空撮影と現場運用・データ管理負担の根拠）に有効．

3. **Takagi and Hirano (2019)**
   * **書誌**：M. Takagi and R. Hirano, *"Proposal and Evaluation of A Method for Automatically Classifying Images of Agricultural Work and Animals Acquired with Motion Sensor Cameras,"* *Proc. 2019 IEEE 2nd Int. Conf. Information and Computer Technologies (ICICT)*, pp. 102–108, 2019.
   * **一次情報URL**：https://ieeexplore.ieee.org/xpl/tocresult.jsp?isnumber=8710850 （ICICT 2019 Proceedings 目次，pp. 102–108）
   * **ローカル保存**：`Proposal_and_Evaluation_of_A_Method_for_Automatically_Classifying_Images_of_Agricultural_Work_and_Animals_Acquired_with_Motion_Sensor_Cameras.pdf`
   * **精査知見と推奨引用箇所**：国内果樹園の赤外線動体センサカメラでは野生動物だけでなく農作業者の画像も多数記録されることを示し，両者の自動分類を提案．**3.1.4節**（農地監視では背景のみの空撮影以外に農作業者・車両画像が含まれるため区別を要する根拠）に有効．

4. **Ahumada et al. (2020) [Wildlife Insights]**
   * **書誌**：J. A. Ahumada et al., *"Wildlife Insights: A Platform to Maximize the Potential of Camera Trap and Other Passive Sensor Wildlife Data for the Planet,"* *Environmental Conservation*, vol. 47, no. 1, pp. 1–6, 2020.
   * **一次情報URL**：https://doi.org/10.1017/S0376892919000298
   * **ローカル保存**：`wildlife-insights-a-platform-to-maximize-the-potential-of-camera-trap-and-other-passive-sensor-wildlife-data-for-the-planet.pdf`
   * **精査知見と推奨引用箇所**：リムーバブル媒体依存によるデータ孤立・紛失リスクや集計負担に対し，クラウド上でのAI識別・統計可視化・地図表示・アクセス権管理を統合する基盤を提案．**2.2節 / 4.1節 / 5.5.2節**（通知に加えてクラウドWebダッシュボード・地図・権限管理を統合する意義）に有効．

---

### 2.2 物体検出・カメラトラップ画像解析・SpeciesNet・半自動ワークフロー

5. **Lin et al. (2014) [Microsoft COCO]**
   * **書誌**：T.-Y. Lin et al., *"Microsoft COCO: Common Objects in Context,"* *Computer Vision – ECCV 2014*, pp. 740–755, 2014.
   * **一次情報URL**：https://doi.org/10.1007/978-3-319-10602-1_48
   * **ローカル保存**：`LinMBBGHPRZD_ECCV_2014.pdf`
   * **精査知見と推奨引用箇所**：COCOデータセットの原論文．**3.2.3節**（「COCOデータセットで事前学習された物体検出モデルは80クラスを対象とする」）および **5.4.2節** で必須の基礎引用．

6. **Beery, Van Horn, and Perona (2018)**
   * **書誌**：S. Beery, G. Van Horn, and P. Perona, *"Recognition in Terra Incognita,"* *Computer Vision – ECCV 2018*, pp. 456–473, 2018.
   * **一次情報URL**：https://doi.org/10.1007/978-3-030-01270-0_28 （CVF Open Access: https://openaccess.thecvf.com/content_ECCV_2018/html/Sara_Beery_Recognition_in_Terra_ECCV_2018_paper.html）
   * **ローカル保存**：`Beery_Recognition_in_Terra_ECCV_2018_paper.pdf`
   * **精査知見と推奨引用箇所**：未学習の新規設置地点（trans-location）では背景過学習や6つの阻害要因（照明不良，夜間ブレ，小領域，遮蔽，迷彩，部分写り）で性能が低下する一方，種分類より物体検出の方が汎化性が高く，連続フレーム（シーケンス）利用で検出の汎化誤差を大幅に低減できることを実証．**4.1節**（検出と分類を分離する動機），**5.4.2節**（3枚連続の撮影サイクル単位判定の根拠），**6.2節**（夜間・遮蔽による未検出の議論）に有効．

7. **Tan et al. (2022)**
   * **書誌**：M. Tan et al., *"Animal Detection and Classification from Camera Trap Images Using Different Mainstream Object Detection Architectures,"* *Animals*, vol. 12, no. 15, article 1976, 2022.
   * **一次情報URL**：https://doi.org/10.3390/ani12151976
   * **ローカル保存**：`animals-12-01976.pdf`
   * **精査知見と推奨引用箇所**：昼間カラー画像と夜間赤外線画像でYOLOv5等を評価し，夜間単独モデルは昼間より精度が下がるが昼夜統合学習で全モデルが改善すること，夜間のブレや植生遮蔽・背景類似が誤判定要因となることを実証．**3.1.3節**（昼夜画像の特徴差）および **6.8.2節**（夜間の再現率改善に向けた昼夜画像追加学習の根拠）に有効．

8. **Gadot et al. (2024) [SpeciesNet基盤論文]**
   * **書誌**：T. Gadot, Ș. Istrate, H. Kim, D. Morris, S. Beery, T. Birch, and J. Ahumada, *"To crop or not to crop: Comparing whole-image and cropped classification on a large dataset of camera trap images,"* *IET Computer Vision*, vol. 18, no. 8, pp. 1193–1208, 2024.
   * **一次情報URL**：https://doi.org/10.1049/cvi2.12318
   * **ローカル保存**：`IET Computer Vision - 2024 - Gadot - To crop or not to crop  Comparing whole‐image and cropped classification on a large.pdf`
   * **精査知見と推奨引用箇所**：MegaDetector v5aによる動物領域切り出し＋EfficientNetV2-M分類が全体画像分類よりマクロ平均F1を約25%向上させることを実証し，上位分類階級への集約（Label rollup）と地域許容リストに基づく **Geofencing（ジオフェンス補正）** を提案したSpeciesNetの一次論文．**3.2.4節 / 4.1節 / 5.5.1節**（`SPECIESNET_COUNTRY=JPN` ジオフェンス補正と上位分類階級への繰り上げの直接出典）に必須．

9. **Mulero-Pázmány et al. (2025)**
   * **書誌**：M. Mulero-Pázmány et al., *"Addressing significant challenges for animal detection in camera trap images: a novel deep learning-based approach,"* *Scientific Reports*, vol. 15, article 16191, 2025.
   * **一次情報URL**：https://doi.org/10.1038/s41598-025-90249-z
   * **ローカル保存**：`s41598-025-90249-z.pdf`
   * **精査知見と推奨引用箇所**：空撮影の不均衡や類似種・背景依存に対し，MegaDetector v5転移学習のグローバルモデルと外観グループ別専門モデルの2段階パイプラインを提案（130万枚規模で検証，F1 96.2%）．**4.1節**（段階的推論・グループ別識別の最新研究）に有効．

10. **Hitchcock et al. (2026)**
    * **書誌**：K. Hitchcock, S. Tollington, R. W. Yarnell, L. J. Williams, K. Hamill, and P. Fergus, *"Optimizing the Accuracy and Efficiency of Camera Trap Image Analysis: Evaluating AI Model Performance and a Semi-Automated Workflow,"* *Remote Sensing*, vol. 18, no. 3, article 502, 2026.
    * **一次情報URL**：https://doi.org/10.3390/rs18030502
    * **ローカル保存**：`remotesensing-18-00502.pdf`
    * **精査知見と推奨引用箇所**：再学習後もAI種分類と人手分類には有意差（特に小型種の見逃し）が残ることを示し，「汎用物体検出 → 種分類 → 人手確認」の半自動3段階ワークフローを提案．**4.1節 / 5.5.2節**（観測ダッシュボードで管理者が手動種名精査・誤検出除外を行いAI推定より優先する設計の根拠）に有効．

---

### 2.3 エッジAI・階層型ネットワーク・省電力監視システム

11. **Adami, Ojo, and Giordano (2021)**
    * **書誌**：D. Adami, M. O. Ojo, and S. Giordano, *"Design, Development and Evaluation of an Intelligent Animal Repelling System for Crop Protection Based on Embedded Edge-AI,"* *IEEE Access*, vol. 9, pp. 132125–132139, 2021.
    * **一次情報URL**：https://doi.org/10.1109/ACCESS.2021.3114503
    * **ローカル保存**：`Design_Development_and_Evaluation_of_an_Intelligen.pdf`
    * **精査知見と推奨引用箇所**：PIR起動マイコンとRaspberry Pi 3B+ / Jetson NanoおよびLoRaを組み合わせ，モデル規模・推論速度と動作電力・発熱のトレードオフを実測評価．**4.3節**（エッジ計算機の能力と電力制約のトレードオフ，撮影地点から推論機を分離・集約する動機）に有効．

12. **Lavista Ferres et al. (2026) [Project SPARROW]**
    * **書誌**：J. M. Lavista Ferres et al., *"Project SPARROW and the Future of Conservation Technology,"* arXiv:2606.00108, 2026.
    * **一次情報URL**：https://arxiv.org/abs/2606.00108 （DOI: https://doi.org/10.48550/arXiv.2606.00108）
    * **ローカル保存**：`2606.00108v1.pdf`
    * **精査知見と推奨引用箇所**：太陽光発電・低電力GPU・LEO衛星／GSM通信を各ノードに搭載し，端末内推論の要約結果のみを送信する自律監視プラットフォーム（190日で200万件超収集）．**4.2節**（各撮影地点にソーラー・GPU・広域通信を配備して要約結果のみを送る構成と，省電力カメラを複数展開して共有エッジで選別後に実画像を送る本研究との対比）に有効．

13. **Rahman et al. (2026) [新規追加：階層型エッジAI＋Wi-Fi HaLow監視]**
    * **書誌**：M. A. Rahman, E. Marku, S. Mathew, D. Adami, M. Pagano, and S. Giordano, *"Sustainable Hierarchical Networking for Extreme-Edge AI-Based Wildlife Monitoring in Resource-Constrained Environments,"* *Sensors*, vol. 26, no. 18, article 5942, 2026.
    * **一次情報URL**：https://doi.org/10.3390/s26185942 （MDPIページ: https://www.mdpi.com/1424-8220/26/18/5942）
    * **ローカル保存**：`sensors-26-05942-v2.pdf` / `articles_export_20261216.bib`
    * **精査知見と推奨引用箇所**：ピサ大学グループ（既引用 `[34] Computers2025` の発展研究）による階層型野生動物監視システム．Extreme-edgeノード（Arduino Nano＋PIRイベント起動＋Jetson Orin Nano＋ソーラー給電）からFronthaulに **IEEE 802.11ah（Wi-Fi HaLow）**，Midhaul/BackhaulにPtP無線とStarlink衛星を用い，INT8量子化・分割推論・追跡（DeepSORT）を組み合わせる．PIR駆動とINT8化で日当たり消費電力量を連続動作比95.17%削減（63.76 Wh/day）し，屋外検証で昼間mAP 86.40%・夜間79.37%，100〜160 mの狭帯域HaLowで3.0〜3.5 Mbpsを報告．またLoRaは超低電力だがデータレートが低く推論出力や画像伝送に不向きであることからWi-Fi HaLowを採用している．
      * **3.4節 / 5.6節**：LoRaでは帯域が不足する野生動物監視データ・画像伝送に対し，フロントホールとしてWi-Fi HaLowが有効であることの直接根拠．
      * **4.3節 / 4.4節**：階層型エッジ＋HaLowの最新先行研究として位置付けたうえで，「同研究は各撮影地点（Extreme-edge）自体にJetson Orin Nanoと太陽光電源を配備し63.76 Wh/dayを要する構成であるのに対し，本研究はカメラ端末から推論計算機を完全に省いてPIC電源遮断付きマイコン撮影端末とし，推論を共有エッジサーバ（Raspberry Pi 4B）へ集約して実画像転送・クラウド再判定・種分類を行う」という明確なアーキテクチャ上の差異を示せる最重要比較文献．
      * **6.2節 / 6.8.2節**：同研究の屋外評価でも昼間（86.40%）に対し夜間（79.37%）の検出精度低下が報告されており，夜間検出の難しさの補強にも利用可能．

14. **Cavalcante et al. (2026)**
    * **書誌**：W. Cavalcante, J. Oliveira, R. de Andrade Fernandes, and I. G. Torné, *"Smart Camera Traps in the Field: A Scoping Review of Architecture and Energy Evidence,"* *Journal of Low Power Electronics and Applications*, vol. 16, no. 4, article 48, 2026.
    * **一次情報URL**：https://doi.org/10.3390/jlpea16040048
    * **ローカル保存**：`jlpea-16-00048.pdf`
    * **精査知見と推奨引用箇所**：2021〜2026年のスマートカメラトラップ研究41件を監査したスコーピングレビュー．①ローカル選別は通信を減らす一方で見逃しリスクを上流へ移し破棄データは後段で回復不能であること，②ある層の最適化は計算・トリガ・通信・電源間の制約を消滅させるのではなく移動させること，③通知の実装・技術的到達（測定終点の明示）・被害軽減効果は区別すべきこと，④マイコン単体や一部状態の電力測定だけで長期自律稼働を主張すべきでないことを体系化．**1.3節 / 2.1〜2.3節 / 4.4節 / 6.4.2節 / 6.6節** において，本論文の設計思想と厳密な評価境界設定を支える総括文献として極めて有効．

---

### 2.4 Wi-Fi HaLow（IEEE 802.11ah）規格・実機評価・実験機材

15. **IEEE Std 802.11ah-2016 (2017)**
    * **書誌**：*IEEE Standard for Information technology--Telecommunications and information exchange between systems - Local and metropolitan area networks--Specific requirements - Part 11: Wireless LAN Medium Access Control (MAC) and Physical Layer (PHY) Specifications Amendment 2: Sub 1 GHz License Exempt Operation*, IEEE Std 802.11ah-2016, pp. 1–594, 2017.
    * **一次情報URL**：https://doi.org/10.1109/IEEESTD.2017.7920364
    * **ローカル保存**：`引用情報.txt`
    * **精査知見と推奨引用箇所**：Sub-1 GHz Wi-Fi（RAW，TWTを含む）の一次標準規格．**3.4.1節 / 3.4.2節** で必須引用．

16. **Hakim et al. (2025)**
    * **書誌**：M. A. Hakim et al., *"Experimental Testing of IEEE 802.11ah Wi-Fi HaLow Hardware in LOS and NLOS Scenarios for Surveillance Applications,"* *Proc. 2025 5th Int. Conf. Electronic and Electrical Engineering and Intelligent System (ICE3IS)*, pp. 395–400, 2025.
    * **一次情報URL**：https://doi.org/10.1109/ICE3IS66769.2025.11280993
    * **ローカル保存**：`引用情報.txt`
    * **精査知見と推奨引用箇所**：監視用途向けに市販Wi-Fi HaLow機器を見通し（LOS）および遮蔽（NLOS）条件で実機検証．**3.4.1節** および **6.5.2節**（見通しに加えて樹木・建物による遮蔽条件での測定を計画する根拠）に有効．

17. **Chounos, Kyriakou, and Korakis (2025)**
    * **書誌**：K. Chounos, K. Kyriakou, and T. Korakis, *"Scalability and Performance Evaluation of IEEE 802.11ah IoT Deployments: A Testbed Approach,"* *Proc. 2025 21st Int. Conf. Distributed Computing in Smart Systems and the Internet of Things (DCOSS-IoT)*, pp. 858–865, 2025.
    * **一次情報URL**：https://doi.org/10.1109/DCOSS-IoT65416.2025.00131 （arXiv: https://arxiv.org/abs/2508.03146）
    * **ローカル保存**：`引用情報.txt`
    * **精査知見と推奨引用箇所**：実機テストベッドにより，複数端末展開時のチャネル競合・隣接チャネル干渉（ACI）によるスループット低下と電力への影響を検証．**3.4.2節** および **6.5.5節**（単一送信端末の結果を複数カメラ同時通信へ一般化せず競合を追加評価課題とする根拠）に有効．

18. **サイレックス・テクノロジー AP-100AH 日本モデル**
    * **一次情報URL**：https://www.silex.jp/products/accesspoint/list/ap100ah
    * **ローカル保存**：`AP-100AH 日本モデル｜IEEE 802.11ah(Wi-Fi HaLow™)対応 アクセスポイント｜サイレックス・テクノロジー株式会社.html`
    * **推奨引用箇所**：**5.6.2節 / 表6.6**（HaLow実験環境のアクセスポイント仕様）．

19. **株式会社ビート・クラフト BC-11AH-A2**
    * **一次情報URL**：https://www.beatcraft.com/products/11ah-2024.html
    * **ローカル保存**：`802.11ah _ Products _ beatcraft.html`
    * **推奨引用箇所**：**5.6.2節 / 表6.6**（HaLow実験環境の送信端末HAT仕様）．

20. **Newracom NRC7394**
    * **一次情報URL**：https://newracom.com/products/nrc7394
    * **ローカル保存**：`製品 _ NRC7394.html`
    * **推奨引用箇所**：**3.4.1節 / 6.5.1節**（BC-11AH-A2搭載のWi-Fi HaLow SoCおよび `NRC7394 SW PKG v1.3.2` の仕様出典）．

---

## 3. その他補足推奨の機器仕様書・標準規格（4件）

本文中の仕様値・機器説明の一次出典として，必要に応じて追加を推奨する資料．

| 対象 | 用途・本文中の該当箇所 | 一次情報URL |
| :--- | :--- | :--- |
| **NEC Aterm HT100LN 仕様表** | **5.2節（表5.1）/ 5.6.1節 / 6.6.2節**：LTEルータの仕様および**最大消費電力「約6 W」**の一次出典（執筆確認メモの解消に必須）． | https://www.aterm.jp/product/atermstation/product/mobile/ht100ln/spec.html |
| **ARIB STD-T108 標準規格** | **5.6.2節 / 6.5.1節 / 6.5.3節**：国内920 MHz帯における送信時間制限（Duty制御）の制度・規格根拠． | 概要: https://www.arib.or.jp/kikaku/kikaku_tushin/desc/std-t108.html<br>英語版PDF(v1.5): https://www.arib.or.jp/english/html/overview/doc/5-STD-T108v1_5-E1.pdf |
| **OV5640 カメラモジュール** | **5.2節 / 5.3節**：提案カメラ端末に搭載する5メガピクセルCMOSカメラモジュールの仕様出典． | Seeed製品頁: https://www.seeedstudio.com/OV5640-Camera-for-XIAO-ESP32S3-Sense-With-Heat-Sink-p-5739.html<br>OmniVision仕様書(Toradex公開PDF): https://docs1.toradex.com/103996-omnivision-ov5640-datasheet.pdf |
| **Ltl Acorn LTL-6210 ULTRA** | **5.4.1節**：共有エッジサーバのFTP受信に収容可能な既製品カメラの例示出典． | https://www.ltlacorn.com/product/ltl-acorn-ltl-6210-ultra-3k-uhd-wifi-trail-camera/ |

---

## 4. 章・節別の追加引用配置マップ

| 章・節 | 追加・補強を推奨する文献キー | 補強される論点 |
| :--- | :--- | :--- |
| **第1章** 1.1〜1.3 | `Burton2015`, `Newey2015`, `Cavalcante2026` | カメラ調査の普及，空撮影・現場保守負担，一次選別の非対称性と評価境界 |
| **第2章** 2.1〜2.3 | `Cavalcante2026`, `Newey2015`, `Ahumada2020` | 通知と被害軽減効果の区別，誤トリガ・電池消耗，媒体回収のデータ孤立と集約意義 |
| **第3章** 3.1（撮影・空撮影） | `Burton2015`, `Tan2022`, `Takagi2019`, `Newey2015` | 検知条件依存，昼夜画像の特徴差，国内農地での農作業者混在，空撮影負担 |
| **第3章** 3.2（物体検出・SpeciesNet） | `Lin2014`, `Gadot2024` | COCO 80クラスの原論文，SpeciesNetの切り出し分類とジオフェンス補正の一次論文 |
| **第3章** 3.4（Wi-Fi HaLow） | `IEEE80211ah`, `NewracomNRC7394`, `Hakim2025`, `Chounos2025`, `Rahman2026Sensors` | IEEE 802.11ah一次規格，SoC，監視向けLOS/NLOS実機評価，複数台競合，野生動物監視への適合 |
| **第4章** 4.1（自動解析） | `Beery_2018_ECCV`, `Gadot2024`, `MuleroPazmany2025`, `Tan2022`, `Hitchcock2026`, `Ahumada2020` | 新規地点汎化，検出＋切り出し分類，2段階専門モデル，昼夜統合学習，人手確認併用ワークフロー，クラウド管理基盤 |
| **第4章** 4.2（通信型監視） | `LavistaFerres2026` | ソーラー＋GPU＋衛星搭載の自律ノード（要約送信）と提案方式（省電力カメラ＋共有エッジ＋画像送信）の対比 |
| **第4章** 4.3〜4.4（省電力・位置付け） | `Adami2021`, `Adhikari2025`(2026刊行版), `Rahman2026Sensors`, `Cavalcante2026` | エッジ電力トレードオフ，Extreme-edge GPU＋HaLow構成（63.76 Wh/day）と本研究（推論分離＋PIC電源遮断）の対比，制約移動と評価境界 |
| **第5章** 5.2〜5.6（提案手法） | `OV5640`, `AtermHT100LN`, `LTL6210`, `Lin2014`, `Beery_2018_ECCV`, `Gadot2024`, `Hitchcock2026`, `Ahumada2020`, `BeatCraftBC11AHA2`, `SilexAP100AH`, `ARIB_STDT108` | 採用機器仕様，サイクル単位選別，JPNジオフェンス，手動種名確認優先のWeb管理基盤，HaLow実験機材と920 MHz帯規格 |
| **第6章** 6.2〜6.8（評価・考察） | `Beery_2018_ECCV`, `Tan2022`, `Rahman2026Sensors`, `Cavalcante2026`, `NewracomNRC7394`, `ARIB_STDT108`, `Hakim2025`, `Chounos2025`, `AtermHT100LN`, `Burton2015` | 夜間の遮蔽・低コントラスト未検出と昼夜追加学習，通知終点・電力評価境界，HaLow遮蔽・複数台競合計画，ルータ6 W仕様出典，機種条件差の留保 |

---

## 5. 章・節・行番号別の具体的な引用・加筆文案

本論文の文体（現在形，主題文から始める段落構成，実証範囲と未検証範囲の厳格な区別）に合わせた具体的な反映案を示す．

### 第1章 序論（`chapters/01_introduction.tex`）

* **1.1 研究背景（L7）** — `Burton2015` の追加
  * 案：`無人で撮影するトレイルカメラが出現状況の把握を支援する\cite{Burton2015,Beery2019,IEICE2020}．`
* **1.2 従来システムの課題（L19）** — `Newey2015` の追加
  * 案：`全画像を転送する構成では，空撮影画像も保存容量と通信データ量を消費するため，撮影後の画像選別が必要となる\cite{Newey2015,Beery2019}．`
* **1.3 研究目的（L41, L46）** — `Cavalcante2026` の追加
  * L41案：`この役割分担では，一次選別を通過する空撮影画像を後段で確認できる一方，一次選別で除外する動物画像は回復できない\cite{Cavalcante2026}．`
  * L46案：`また，市販カメラ画像による検出モデルの選別評価と，無線通信およびマイコン単体待機時の消費電力に関する基礎測定，ならびに提案システム全体の実装機能の範囲を明確に区別する\cite{Cavalcante2026}．`

---

### 第2章 背景（`chapters/02_research_background.tex`）

* **2.1 獣害対策における動物出現情報の役割（L16）** — `Cavalcante2026` の追加
  * 案：`一方，カメラの導入や通知の実現だけでは，農作物被害が減少することを示せない\cite{Cavalcante2026}．`
* **2.2 画像回収と確認作業の負担（L21, L26, L32）** — `Ahumada2020`, `Newey2015`, `Cavalcante2026` の追加
  * L21案：`複数の監視地点を維持する場合には，移動と回収の作業が必要となり，確認できる情報の鮮度は回収頻度に依存するほか，記憶媒体ごとの個別保管はデータの分散や紛失の要因ともなる\cite{Newey2015,Ahumada2020}．`
  * L26案：`動体センサによる撮影では，背景の変化に対する反応や撮影時点での対象の移動によって空撮影画像が生じ\cite{Newey2015}，カメラトラップの収集画像全体の70〜90\%を占める場合もある\cite{BeeryMegaDetector}．`
  * L32案：`特に，選別で除外した画像をクラウドへ送らない構成では，後段の処理がその画像を再確認できない\cite{Cavalcante2026}．`
* **2.3 屋外設置における通信と電源の制約（L44）** — `Cavalcante2026` の追加
  * 案：`そのため，起動時や推論時のピーク値だけでなく，状態ごとの継続時間を含む電力量が重要となる\cite{Cavalcante2026}．`

---

### 第3章 前提知識（`chapters/03_preliminaries.tex`）

* **3.1.1〜3.1.2 トレイルカメラと動体検知（L11, L19）** — `Burton2015` の追加
  * L11案：`人が常駐しない場所で野生動物の出現状況や活動を調べる手段として用いられる\cite{Burton2015,Beery2019,IEICE2020}．`
  * L19案：`一度の検知で撮影する枚数や撮影間隔，感度や設置高さなどの条件は機器と設定によって異なり，動物の検出されやすさに影響する\cite{Burton2015}．`
* **3.1.3 昼間・夜間の撮影（L33）** — `Tan2022` の追加
  * 案：`また，夜間画像の明るさは照明の届く範囲や対象までの距離に左右され，対象の移動に伴うブレや遮蔽と相まって遠方の動物や背景が不鮮明になる場合がある\cite{Tan2022}．`
* **3.1.4 空撮影画像（L39, L43, L47）** — `Takagi2019`, `Newey2015` の追加
  * L39案：`農地周辺の監視では農作業者や車両が記録される場合もあり\cite{Takagi2019}，人や車両が写る画像は背景のみの画像とは異なるため，動物を含まない画像がすべて空撮影画像になるわけではない．`
  * L43案：`前者には，背景と異なる赤外放射を示す草木の揺れや，カメラ自体の揺れに伴う入射放射の変化が該当する\cite{Newey2015,Welbourne2016}．`
  * L47案：`空撮影画像は保存容量や電池を消費し，確認作業の負担となる\cite{Newey2015,Beery2019,BeeryMegaDetector}．`
* **3.2.3 YOLO（L95）** — `Lin2014` の追加
  * 案：`COCOデータセット\cite{Lin2014}で事前学習された物体検出モデルは80クラスを対象とする．`
* **3.2.4 MegaDetectorとSpeciesNet（L103〜L105）** — `Gadot2024` の追加
  * L103案：`SpeciesNetは，カメラトラップ画像を対象として2,400種以上の動物等を分類するグローバルモデルおよびソフトウェア基盤である\cite{Gadot2024,SpeciesNetDocs,Rajmohan2026}．`
  * L105案：`さらに，撮影国や地域の情報を与えることで，生息地域外の候補を上位の科・属へ繰り上げる地理的補正（ジオフェンス処理）を備える\cite{Gadot2024}．`
* **3.4.1〜3.4.2 Wi-Fi HaLow（L143〜L146, L153〜L158）** — `IEEE80211ah`, `NewracomNRC7394`, `Hakim2025`, `Rahman2026Sensors`, `Chounos2025` の追加
  * L143〜L146案：
    `Wi-Fi HaLowは，IEEE 802.11ah規格\cite{IEEE80211ah}に基づく無線LAN技術であり，1\,GHz未満の周波数帯を利用する．`
    `広い範囲に分散するIoT機器の接続を目的とし，IPネットワーク上でデータを扱えることを特徴とする\cite{Tian2021,HaLowOverview,HaLowMM6108,NewracomNRC7394}．`
    `実機を用いた性能評価においても，屋外での数百mから約1\,km規模の通信成立性と，LoRaなどの狭帯域通信では扱いにくい監視カメラ等の画像・推論データ伝送に適用可能なスループットが報告されている\cite{Maudet2023,Hakim2025,Rahman2026Sensors}．`
    `ただし，2.4\,GHz帯や5\,GHz帯のWi-Fiと比べて低い周波数帯を用いるものの，実際の通信距離と転送速度は送信電力，帯域幅，アンテナ，受信感度および見通し外（NLOS）の障害物などの条件に依存する\cite{Maudet2023,Hakim2025}．`
  * L153, L156, L158案：L153・L156を `\cite{IEEE80211ah,Tian2021}` とし，L158を `これらの機能や複数端末接続時の実効性能は，端末数，チャネル競合，データ量および通信間隔などの条件に依存する\cite{Tian2021,Chounos2025}．` とする．

---

### 第4章 関連研究（`chapters/04_related_work.tex`）

* **4.1 トレイルカメラ画像の自動解析**
  * **L17の直後（`Tabak2019` と `Beery2019` の間）に `Beery_2018_ECCV` を追加**：
    > Beeryら\cite{Beery_2018_ECCV}は，学習に用いた設置地点と異なる新規地点では，背景への過学習や照明不良・遮蔽などの要因により種分類器の性能が大きく低下する一方，物体検出器は地点間の汎化誤差が比較的小さく，連続撮影フレームの利用によってさらに改善することを示している．
  * **L21の直後（`Beery2019` と `Rajmohan2026` の間）に `Gadot2024`, `MuleroPazmany2025`, `Tan2022` を追加**：
    > Gadotら\cite{Gadot2024}は，数千万枚規模のカメラトラップ画像を用いて，MegaDetectorによる切り出し領域の分類が画像全体の直接分類に対してマクロ平均F1を約25\%向上させることを実証し，低信頼度時や生息地域外の予測を上位分類階級へ繰り上げるジオフェンス処理を提案している．Mulero-P\'azm\'anyら\cite{MuleroPazmany2025}も，MegaDetectorからの転移学習によるグローバルモデルと外観グループ別の専門モデルを組み合わせる2段階構成によって，空撮影の不均衡や類似種の識別性能を改善している．また，Tanら\cite{Tan2022}は昼間カラー画像と夜間赤外線画像を用いた物体検出モデルの比較から，夜間画像は単独では精度が低下しやすいものの，昼夜画像を統合して学習することで検出性能が向上することを示している．
  * **L30の直後（`Fennell2022` の後）に `Hitchcock2026` と `Ahumada2020` を追加**：
    > Hitchcockら\cite{Hitchcock2026}も，再学習後のAI種分類器と人手分類の間に依然として有意な精度差が残ることを示し，汎用物体検出と種分類に人手確認を組み合わせた半自動ワークフローを提案している．さらに，Ahumadaら\cite{Ahumada2020}はWildlife Insights基盤において，クラウド上でのAI識別と統計可視化，地図表示および閲覧権限管理を統合し，記憶媒体に依存したデータ分散を解消する構成を示している．
* **4.2 通信型の監視・通知システム**
  * **L40の直後（`Whytock2023` の後）に `LavistaFerres2026` を追加**：
    > Lavista Ferresら\cite{LavistaFerres2026}も，太陽光発電，低消費電力GPUおよび低軌道衛星または携帯電話網を一体化した自律監視ノード（SPARROW）を開発し，端末内推論の要約結果を遠隔送信して長期間の連続運用を実証している．ただし，各撮影地点にGPUと発電設備および広域通信手段を配備して要約データのみを送る構成は，撮影専用の小型端末を複数展開して共有エッジサーバで選別後の実画像を転送する本研究とは機器配置と送信内容が異なる．
* **4.3 省電力化と通信量削減**
  * **L62の直後（`Zualkernan2022` と `Adhikari2025` の間）に `Adami2021` を追加**（あわせて `Adhikari2025` の書誌を2026年 *Electronics* 刊行版へ更新）：
    > Adamiら\cite{Adami2021}も，PIR起動マイコンとRaspberry PiまたはJetson Nanoを組み合わせた獣害対策システムにおいて，推論スループットと動作時の消費電力・熱設計がトレードオフとなることを実測している．
  * **L90の直後（`Computers2025` Rahman 2025 の直後）に `Rahman2026Sensors` を追加**：
    > さらにRahmanら\cite{Rahman2026Sensors}は，PIRイベント駆動のマイコンとJetson Orin Nanoを備える撮影ノードからWi-Fi HaLowで集約拠点へ接続し，量子化や分割推論と追跡を組み合わせる階層型監視ネットワークを提案している．同研究はLoRaでは帯域が不足する監視データ伝送へのWi-Fi HaLowの適合性と，連続動作に対する大幅な電力量削減（63.76\,Wh/日）を実証している一方，各撮影地点にGPU計算機と太陽光電源を配置する設計である．本研究では，撮影端末から推論計算機を切り離して電源遮断制御付きのマイコン端末とし，推論を共有エッジサーバ側へ集約する構成を採る．
* **4.4 本研究の位置付け（L99〜L101）** — `Cavalcante2026` の追加
  * L99〜L100案：
    `ただし，Cavalcanteら\cite{Cavalcante2026}が41件のスマートカメラトラップ研究のレビューで指摘するように，段階的な処理や管理機能の導入は計算・通信・電源間の制約を移動させるものであり，それだけで検出性能，消費電力，通知時間が同時に改善されるとは限らない．`
    `一次選別で除外した動物画像は後段の再判定や種分類で回復できず，また個別状態の電力値や通知機能の実装のみからシステム全体の長期自律稼働や対策効果を断定することもできない\cite{Cavalcante2026}．`

---

### 第5章 提案手法（`chapters/05_system.tex`）

* **5.2〜5.3 使用機器仕様（L52, L55, L80, L220）** — `OV5640`, `AtermHT100LN` の追加
  * OV5640カメラモジュール初出（L80）に `\cite{OV5640}`，NEC Aterm HT100LN（L220）に `\cite{AtermHT100LN}` を付与．
* **5.4.1 既製品カメラ収容（L139）** — `LTL6210` の追加
  * `既製品カメラ（LTL-6210 ULTRA 4G\cite{LTL6210}など）`
* **5.4.2 一次選別とサイクル単位判定（L148, L158）** — `Lin2014`, `Beery_2018_ECCV` の追加
  * L148：`COCOデータセット\cite{Lin2014}で事前学習されたYOLOv8n\cite{UltralyticsYOLOv8}`
  * L158末尾に補足または引用：`連続撮影フレームを束ねて判定することで，単一フレームでの一時的な遮蔽や照明不良による見逃しを抑える狙いがある\cite{Beery_2018_ECCV}．`
* **5.5.1 再判定とSpeciesNet種分類（L175, L178, L183）** — `MegaDetectorDocs`, `Gadot2024` の追加
  * L175：`MegaDetector v5a\cite{MegaDetectorDocs}`
  * L178：`SpeciesNet v4.0.3a\cite{Gadot2024,SpeciesNetDocs,Rajmohan2026}`
  * L183：`モデルの生息地域データに基づくジオフェンス補正\cite{Gadot2024}を適用し，地域外の候補を科などの上位分類階級へ繰り上げる．`
* **5.5.2 Webインタフェース（L188, L212）** — `Ahumada2020`, `Hitchcock2026` の追加
  * L188：`クラウドサーバには統合Webインタフェースを実装する\cite{Ahumada2020}．`
  * L212：`統計集計では，AI分類に残る誤判定を人手確認で補う半自動運用の考え方\cite{Hitchcock2026}に基づき，管理者の手動確認結果をAI推定値より優先し，「動物なし」と確認された誤検出イベントは観測件数から除外する．`
* **5.6.1〜5.6.2 Wi-Fi HaLow構成（L225, L231）** — `Hakim2025`, `Rahman2026Sensors`, `BeatCraftBC11AHA2`, `SilexAP100AH`, `IEEE80211ah`, `ARIB_STDT108` の追加
  * L225：`実機評価で長距離の画像・データ伝送への適合性が示されており\cite{Maudet2023,Hakim2025,Rahman2026Sensors}`
  * L231：`送信端末にはRaspberry Pi 4BとBeatCraft BC-11AH-A2\cite{BeatCraftBC11AHA2}を用い，silex AP-100AH(JP)\cite{SilexAP100AH}へIEEE 802.11ah\cite{IEEE80211ah}（国内920\,MHz帯\cite{ARIB_STDT108}）で接続する．`

---

### 第6章 評価（`chapters/06_evaluation.tex`）

* **6.2 参照モデルに対する動物検出結果の一致（L90）** — `Beery_2018_ECCV`, `Tan2022` の追加
  * 案：`夜間の例では画面下部の動物に植物が重なり，周囲とのコントラストも限られる．このような植生による遮蔽や夜間の低コントラスト・ブレは，カメラトラップ画像における未検出の代表的な要因として報告されている\cite{Beery_2018_ECCV,Tan2022}．`
* **6.4.2 通知処理時間（L170）** — `Cavalcante2026` の追加
  * 案：`この時間の終点はメール通知処理の完了であり，利用者の端末でのメール受信や閲覧，および対策行動までの時間とは区別する\cite{Cavalcante2026}．`
* **6.5 Wi-Fi HaLowによる画像転送の評価計画（L224, L242, L275, L286）** — `NewracomNRC7394`, `Hakim2025`, `ARIB_STDT108`, `Chounos2025` の追加
  * L224：`NRC7394 SW PKG v1.3.2\cite{NewracomNRC7394}`
  * L242：`追加評価として，対応する帯域幅での比較と，樹木や建物による遮蔽（NLOS）条件での測定を検討する\cite{Hakim2025}．`
  * L275：`国内920\,MHz帯の送信時間制限（Duty制御）\cite{ARIB_STDT108}に伴う待機も測定時間に影響し得るため，制御設定を条件に含めて解釈する．`
  * L286：`単一送信端末の結果を複数カメラの同時通信性能へ一般化せず，台数増加時のチャネル競合や干渉の影響\cite{Chounos2025}は追加評価の対象とする．`
* **6.6 消費電力と連続稼働時間（L294, L316, L320）** — `Cavalcante2026`, `AtermHT100LN` の追加
  * L312またはL320：`状態別の実測値と動作頻度を結び付けた電力収支の評価が必要であり，最大値とアイドル値による概算を長期間の平均消費電力や自律稼働時間の根拠として用いることはできない\cite{Cavalcante2026}．`
  * L316：`LTEルータ（NEC Aterm HT100LN）の仕様上の最大消費電力である約6\,W\cite{AtermHT100LN}を加えると，合計は約8\,Wと見積もられる．`
* **6.8.2 見逃しと転送対象削減の関係（L349, L352）** — `Rahman2026Sensors`, `Tan2022` の追加
  * L349〜L352：夜間画像の検出性能低下は他の屋外エッジAI評価でも報告されており（`\cite{Rahman2026Sensors}`），今後の課題である「夜間画像を用いる追加学習（昼夜統合学習）`\cite{Tan2022}`」の有効性の根拠として引用．
* **6.8.4 評価の限界（L362）** — `Burton2015` の追加
  * L362：`また，カメラ機種や設置条件の違いは検出特性に影響するため\cite{Burton2015}，市販カメラ画像に対する選別結果をOV5640を用いる自作カメラ端末へ適用するには，解像度，夜間照明の照射範囲，画角などの条件差を確認する必要がある．`

