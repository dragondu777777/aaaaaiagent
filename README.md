# 门店宣传片

本地商家宣传片生成工具（代码仓库）。

- 代码：make_promo.py、web/（页面与服务）、bgm/（背景音乐）
- 大文件（配音模型、FFmpeg、Python 运行时、字体）不进仓库，留在本机 promo-video 文件夹
- 更新：双击 更新.bat 拉最新代码，重启应用生效
- 大模型文案：复制 config.json.example 为 config.json，填自己的 DeepSeek 密钥
- 配音：3 个 Piper 离线音色（本机生成）+ 6 个 Edge TTS 在线音色（需联网，失败自动回退 Piper）
- 字幕：Edge 音色默认逐词字幕（字跟着声音逐词变亮），Piper 音色为整句字幕
- Edge TTS 依赖：Windows 便携包需把 edge-tts 依赖装进 python\Lib\site-packages
  （edge-tts 及其依赖 aiohttp 等；见“edge-tts依赖包.zip”，解压覆盖即可；或在该 Python 下运行 pip install edge-tts）
- 配音失败保护：Edge 有音频、没词级时间戳时照用音频、只降级字幕；Piper 全部后端失败时
  明确报错、不出无声成片；成片生成后会检查有没有音频轨。华燕是 espeak 型音色，
  程序会自动把 ESPEAK_DATA_PATH 指到随包带的 espeak-ng-data（bin\piper\ 下）。
- 自检.bat 会逐个测 Edge 在线配音、Piper 三个音色和一条完整生成，每步写通过/失败进自检日志.txt
