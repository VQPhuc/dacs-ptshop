from PIL import Image
import sys

def remove_white_bg(img_path):
    try:
        img = Image.open(img_path)
        img = img.convert("RGBA")
        datas = img.getdata()

        newData = []
        for item in datas:
            # item is (R, G, B, A)
            # If the pixel is close to white, make it transparent
            if item[0] > 230 and item[1] > 230 and item[2] > 230:
                newData.append((255, 255, 255, 0))
            else:
                newData.append(item)

        img.putdata(newData)
        img.save(img_path, "PNG")
        print("Success")
    except Exception as e:
        print("Error:", e)

if __name__ == "__main__":
    remove_white_bg(r"c:\Users\QPhuc\Downloads\dacs\frontend\static\img\logo.png")
