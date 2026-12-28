from upload_videos import SelfTubeUploader


if __name__ == "__main__":
    SelfTubeUploader(default_content_type="video", scheduled_mode=True).run()
