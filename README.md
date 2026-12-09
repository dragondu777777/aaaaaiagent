# 门店宣传片

本地商家宣传片生成工具（代码仓库）。

- 代码：make_promo.py、web/（页面与服务）、bgm/（背景音乐）
- 大文件（配音模型、FFmpeg、Python 运行时、字体）不进仓库，留在本机 promo-video 文件夹
- 更新：双击 更新.bat 拉最新代码，重启应用生效
- 大模型文案：用已配的豆包（方舟）key 和接入点，不用另外配密钥
- 配音：3 个 Piper 离线音色（本机生成）+ 6 个 Edge TTS 在线音色（需联网，失败自动回退 Piper）
- 字幕：Edge 音色默认逐词字幕（字跟着声音逐词变亮），Piper 音色为整句字幕
- Edge TTS 依赖：Windows 便携包需把 edge-tts 依赖装进 python\Lib\site-packages
  （edge-tts 及其依赖 aiohttp 等；见“edge-tts依赖包.zip”，解压覆盖即可；或在该 Python 下运行 pip install edge-tts）
- 配音失败保护：Edge 有音频、没词级时间戳时照用音频、只降级字幕；Piper 全部后端失败时
  明确报错、不出无声成片；成片生成后会检查有没有音频轨。华燕是 espeak 型音色，
  程序会自动把 ESPEAK_DATA_PATH 指到随包带的 espeak-ng-data（bin\piper\ 下）。
  文件夹路径里有中文也不怕：程序会把 espeak 数据复制到系统临时目录下的纯英文
  目录再用，不用再手动把文件夹移到 D:\promo-video。
- 自检.bat 会逐个测 Edge 在线配音、Piper 三个音色和一条完整生成，每步写通过/失败进自检日志.txt
- 晓辰（zh-CN-XiaochenNeural）已知问题：它在 Edge 免费端点上偶发失败（同机上晓晓/云扬正常时它也可能失败，属服务端波动/限流，非配置问题）。试听失败会重试 1 次，仍失败会在页面上显示具体原因；生成失败会自动回退华燕，并在结果页明确提示“已用华燕代替”，不会让你误以为听到的就是晓辰。
- 试听缓存：/preview 返回前会校验文件有效，坏缓存（0 字节/半截文件）会自动删掉重合，不会一直播坏文件。如某个音色试听一直没声，可手动删 web\\preview\\ 下对应的 mp3 再点一次。
