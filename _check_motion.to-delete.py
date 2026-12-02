from PIL import Image
import numpy as np
for pair in [('frame_start.jpg','frame_mid.jpg'),('frame_mid.jpg','frame_end.jpg'),('frame_start.jpg','frame_end.jpg')]:
    a = np.asarray(Image.open('_verify_out/'+pair[0]).convert('L')).astype(float)
    b = np.asarray(Image.open('_verify_out/'+pair[1]).convert('L')).astype(float)
    print(pair, 'mean_abs_diff=', round(np.abs(a-b).mean(),2))
