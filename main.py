"""Launch the local editor. All defaults live in settings.py."""

import sys

import settings


def main():
    if settings.SHOW_WINDOW:
        from studio.server import serve

        serve()
    else:
        from spiral import Drawing, choose_image
        from spiral.output import render

        drawing = Drawing(
            settings, choose_image(settings), complete=settings.HEADLESS_FORMAT != "mp4"
        )
        render(drawing, settings.HEADLESS_FORMAT)
        print(drawing.folder)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
