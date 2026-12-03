## 2.3 Test protocol

数据按板号划分，同一块板的所有图像归入同一子集。表 2 的检出率在全部 12 块测试板上计算。定位误差仅在 9 块板上计算，另 3 块属于缺少位置标定记录的批次 C。两项指标均先按板计算，再在各自的分析集内取板间算术平均。汇总作业 E42 读取缓存预测 P07，未重新执行推理。生成 P07 的模型版本尚待确认。

Data were split by panel ID, with all images from a panel assigned to the same subset. The detection rate in Table 2 was calculated for all 12 test panels. Localization error was calculated for nine panels after excluding the three panels in batch C, for which position calibration records were unavailable. Each metric was calculated per panel and then averaged across the panels in its analysis set. The aggregation job E42 used cached predictions P07 without rerunning inference. The version of the model that generated P07 remains unconfirmed.
