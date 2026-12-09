import shutil
from pathlib import Path
from datetime import datetime
import argparse
import functools
import hashlib
import subprocess

from PIL import Image
from pillow_heif import register_heif_opener

import storage

register_heif_opener()

'''
desc:
Automatically import files and sort them into JPG, RAW, and video files.
Needs input to pick the date, set the title, and set camera name if it
cannot be determined from the image files.

usage:
python3 ./pwimport.py <savedir>
'''

def make_dir_protected(ddir):
    '''
    make the directory in a protected way, fails if directory cant be made
    tries to make the parent directories if not available
    also doesn't fail if directory already exists
    '''

    try:
        Path(ddir).mkdir(parents=True)
    except:
        raise Exception('Creation of the directory {} failed'.format(ddir))
    else:
        print('Successfully created the directory {} '.format(ddir))

def get_all_files_with_ext(volumedir, exts):
    '''
    recursive search in directory of all files in list of extensions
    gets both the path and the date of creation as a datetime
    returns a dictionary where the keys are the dates and values are the files
    '''

    files = {}
    datetimes = []
    paths = []
    for ext in exts:
        for path in Path(volumedir).rglob('*.'+ext):
            ctime = path.stat().st_mtime # gets the time in unix time (seconds)
            file_datetime = datetime.fromtimestamp(ctime)

            datetimes.append(file_datetime)
            paths.append(path)

            date = file_datetime.date()

            try:
                files[date].append(path)
            except KeyError:
                files[date] = []
                files[date].append(path)

    return files

def copy_files(filenames, data_dir):
    '''
    copy files using copy2 to preserve as much metadata as possible
    '''

    for el in filenames:
        print('Copying {} to {}'.format(el,data_dir))
        shutil.copy2(el,data_dir)

def is_valid_volumedir(directory):
    '''
    make sure that the source search directory is a mounted volume
    check that it's some form of external storage like an SD card
    *** NOT IDIOT PROOF! ***
    idk how to make it so that it cant search the entire hdd
    '''

    is_good = False
    directory = directory.resolve()
    if Path('/Volumes') in directory.parents:
        if directory.is_mount():
            is_good = True

    return is_good

def get_camera_name(image_filename):
    '''
    naive way of trying to get the camera name from the exif data
    probably likely to fail, but good enough for now
    '''

    image = Image.open(image_filename)
    exif = image.getexif()
    camera_name = exif[272]
    return camera_name.strip()

def get_focal_length(image_filename):
    '''
    naive way of trying to get the camera name from the exif data
    probably likely to fail, but good enough for now
    returns focal length in mm
    '''

    image = Image.open(image_filename)
    exif = image.getexif()
    focal_length = exif.get_ifd(0x8769)[37386]
    return focal_length

def get_total_bytes(filenames):
    '''
    nice functional programming way to get total bytes of all files in a list
    '''
    return functools.reduce(lambda a,b: a+b, map(storage.get_file_size, filenames))

def get_sha256(image_filename):
    h = hashlib.sha256()
    with open(image_filename, 'rb') as f:
            h.update(f.read())

    return h.hexdigest()

def get_mounted_volumes():
    '''
    just gets all of the volumes at the mountpoint /Volumes on MacOS
    Ignores the Macintosh HD point
    '''
    ignore = ['Macintosh HD']
    return tuple(vol for vol in Path('/Volumes').iterdir() if vol.stem not in ignore)

def eject_disk(sd_path):
    '''
    ejects a disk after done copying over the files
    '''

    if is_valid_volumedir(sd_path):
        subprocess.run(["diskutil", "eject", str(sd_path)], check=True)
        print("SD card safely ejected.")
    else:
        print("Can't eject, not a mounted directory.")

def pwimport(args):
    '''
    main routine for copying 
    '''

    if args.volumedir is not None:
        volumedir = Path(args.volumedir)
    else:
        volumes = get_mounted_volumes()

        print('Volumes detected:')
        for i,vol in enumerate(volumes):
            print(f'[{i:d}] {vol}')

        res = input('Select volume: ')
        if res == '':
            print('No volume selected, exiting!')
            return

        try:
            res = int(res)
        except ValueError:
            raise Exception('Must enter integer value!')

        if res not in range(len(volumes)):
            raise Exception('Must integer value within range!')

        volumedir = volumes[res]

    if args.dry_run:
        print('== DRY RUN ==')

    if not volumedir.is_dir():
        print('[ERROR]: Directory does not exist!')
        return

    # should be something like /Volumes/<dir>
    # also should be valid mount point
    if not args.n:
        if not args.ignore_valid:
            if not is_valid_volumedir(volumedir):
                print('[ERROR]: Invalid search directory!')
                return
    
    # search for files in directory by extension
    # sort jpg, raw and video files separately
    jpg_ext = ['JPG', 'HIF']
    print(f'Searching for {jpg_ext} files')
    jpg_files = get_all_files_with_ext(volumedir, jpg_ext)

    raw_ext = ['NEF', 'CR3', 'RAF', 'ARW', 'DNG']
    print(f'Searching for {raw_ext} files')
    raw_files = get_all_files_with_ext(volumedir, raw_ext)

    video_ext = ['MP4', 'MOV']
    print(f'Searching for {video_ext} files')
    video_files = get_all_files_with_ext(volumedir, video_ext)

    if len(jpg_files)==0 and len(raw_files)==0 and len(video_files)==0:
        print('No JPG, RAW, or video files found! Exiting...')
        return

    # assume all lenses have electronic data
    is_dead_lens = False

    # attempts to get camera name by reading the exif data of the first jpg
    try:
        first_jpg = jpg_files[list(jpg_files.keys())[0]][0]

        camera_name = get_camera_name(first_jpg)
        focal_length = get_focal_length(first_jpg)

        # cant really have a focal length less than 1mm...
        if int(focal_length) == 0:
            is_dead_lens = True

        if camera_name=='Canon EOS R5':
            camera_name='EOS_R5'

        elif camera_name=='NIKON Z f':
            camera_name='NIKON_ZF'

        elif camera_name=='ILCE-7RM5':
            camera_name='SONY_A7R_V'

        elif camera_name=='RICOH GR IV':
            camera_name='RICOH_GR_IV'

        print('Camera name:',camera_name)

    except:
        print('Camera name could not be read.')
        camera_name = input('Camera name: ')

    # get all unique dates to choose from
    unique_dates = list(sorted(set(jpg_files.keys())))

    # print and choose from unique dates
    print('Dates found:')
    storage_sizes = {}
    for i,el in enumerate(unique_dates):

        try:
            # calculate the bytes from only photo files
            photo_bs = get_total_bytes(jpg_files[el]+raw_files[el])
            n_photos = len(jpg_files[el])
        except KeyError:
            photo_bs = 0
            n_photos = 0

        try:
            # calculate the bytes from video files
            video_bs = get_total_bytes(video_files[el])
            n_videos = len(video_files[el])
        except KeyError:
            video_bs = 0
            n_videos = 0

        # sum all bytes, store in a dict for later
        total_bs = photo_bs + video_bs
        storage_sizes[el] = total_bs
        val, unit = storage.best_denomination(total_bs) # gets the best value and the size unit

        print('[{:2}] {}  -> {:4} Photos, {:3} Videos, {:>6.2f} {}'.format(i,el, n_photos, n_videos, val, unit))

    # also print available storage on device
    if args.savedir:
        fs_bs = storage.avail_storage(args.savedir)
        val, unit = storage.best_denomination(fs_bs)
        print('{:.2f} {} available on {}'.format(val, unit, args.savedir))
    else:
        fs_bs = storage.avail_storage(args.savedir)
        val, unit = storage.best_denomination(fs_bs)
        print('{:.2f} {} available on local storage'.format(val, unit))


    str_date_indicies = input('Choose date(s): ') # multiple dates need spaces
    if str_date_indicies == '':
        print('No dates selected, exiting!')
        return

    if '-' in str_date_indicies:
        sp = [int(el) for el in str_date_indicies.split('-')]
        date_indicies = [el for el in range(sp[0],sp[1]+1)]
    else:
        date_indicies = str_date_indicies.split()
        date_indicies = [int(el) for el in date_indicies]

    user_dates = []
    for el in date_indicies:
        user_dates.append(unique_dates[el])

    user_dates = sorted(user_dates)

    # calculate requested bytes of files we want to transfer
    requested_storage = 0
    for el in user_dates:
        requested_storage += storage_sizes[el]

    # exit if we cant transfer the requested dates
    if requested_storage > fs_bs:
        print('Not enough hard drive space! Exiting...')
        return

    # input the title for that date
    # any spaces will be replaced with underscore
    if args.title:
        user_title = args.title
    else:
        user_title = input('Enter title: ')
    user_title = user_title.strip().replace(' ','_')

    # name of the upper directory

    if len(user_dates) == 1:
        dir_name = Path(str(user_dates[0])+'_'+user_title)
    else:
        dir_name = Path('{}_to_{}_{}'.format(user_dates[0], user_dates[-1], user_title))

    if args.savedir:
        dir_name = args.savedir / dir_name

    # expand user path always
    dir_name = dir_name.expanduser()

    # make upper structure
    # date/cameraname
    camera_dir = dir_name / camera_name
    print('Creating folder: {}'.format(camera_dir))
    if not args.dry_run:
        make_dir_protected(dir_name)
        make_dir_protected(camera_dir)

    # make the lower directories and copy files
    # if user_date fails as a key in the dict, that means there are no files of that type for that date
    try:
        jpg_filenames = []
        for el in user_dates:
            jpg_filenames += jpg_files[el]

        jpg_dir = camera_dir / 'JPG'
        if not args.dry_run:
            make_dir_protected(jpg_dir)
            copy_files(jpg_filenames, jpg_dir)

    except KeyError:
        print('No JPG files!')

    try:
        raw_filenames = []
        for el in user_dates:
            raw_filenames += raw_files[el]

        raw_dir = camera_dir / 'RAW'
        if not args.dry_run:
            make_dir_protected(raw_dir)
            copy_files(raw_filenames, raw_dir)

    except KeyError:
        print('No RAW files!')

    try:
        video_filenames = []
        for el in user_dates:
            video_filenames += video_files[el]

        video_dir = camera_dir / 'Videos'
        if not args.dry_run:
            make_dir_protected(video_dir)
            copy_files(video_filenames, video_dir)

    except KeyError:
        print('No video files!')

    if not args.no_eject:
        eject_disk(volumedir)

def main():

    parser = argparse.ArgumentParser(description='Process some integers.')
    parser.add_argument('savedir', type=str, help='Directory to save to')
    parser.add_argument('--volumedir', type=str, help='Directory from which we are importing photos')
    parser.add_argument('-n', action='store_true', help='Ignores protection for import directory')
    parser.add_argument('--dry-run', action='store_true', help='Stops creation of new folders and copying')
    parser.add_argument('--title', type=str, help='Set title in flag instead of waiting for input')
    parser.add_argument('--ignore-valid', action='store_true', help='Ignore check for valid search directory (Which is /Volumes on a Mac)')
    parser.add_argument('--no-eject', action='store_true', help='Do not eject the SD card after done importing')

    parser.add_argument('--separate-dead', action='store_true', help='Separate the dead lens images into another folder')
    args = parser.parse_args()
    args.savedir = Path(args.savedir)

    pwimport(args)
    print('Done!')

if __name__=='__main__':
    main()
