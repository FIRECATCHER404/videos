from upload_videos import MyTubeUploader


if __name__ == "__main__":
    MyTubeUploader(default_content_type="video", scheduled_mode=True).run()
