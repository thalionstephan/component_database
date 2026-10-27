import os


def find_files(root_folder, extensions):
    """
    Searches recursively for all files matching the given extensions.

    Parameters
    ----------
    root_folder : str
        Start folder.
    extensions : list[str]
        File extensions to search for.

    Returns
    -------
    list[str]
        List of matching file paths.
    """

    files_found = []

    for root, dirs, files in os.walk(root_folder):

        for file in files:

            if any(
                file.lower().endswith(ext.lower())
                for ext in extensions
            ):
                files_found.append(
                    os.path.join(root, file)
                )

    return files_found


def summarize_by_extension(files, extensions):
    """
    Count `files` per requested extension, for the confirmation preview.

    Returns a dict {extension: count}, in the order of `extensions`, with
    zero-count extensions left out.
    """
    counts = {}
    for ext in extensions:
        n = sum(1 for f in files if f.lower().endswith(ext.lower()))
        if n:
            counts[ext] = n
    return counts


def delete_files(
    root_folder,
    extensions,
    progress_callback=None,
    cancel_callback=None,
    files=None
):
    """
    Deletes files recursively.

    Parameters
    ----------
    root_folder : str
        Root directory.

    extensions : list[str]
        File extensions to delete.

    progress_callback : callable, optional
        Callback(current, total, message)

    cancel_callback : callable, optional
        Returns True if user requested cancellation.

    files : list[str], optional
        Exactly the files to delete, e.g. the list a confirmation preview
        showed. When given, the folder is not scanned again, so files that
        appeared after the preview are left alone.

    Returns
    -------
    list[dict]

    Example:
    [
        {
            "file": "...",
            "status": "Deleted"
        }
    ]
    """

    if not os.path.isdir(root_folder):
        raise Exception(
            f"Directory does not exist:\n{root_folder}"
        )

    if files is not None:
        files_to_delete = list(files)
    else:
        files_to_delete = find_files(
            root_folder=root_folder,
            extensions=extensions
        )

    total = len(files_to_delete)

    results = []

    if total == 0:
        return results

    for current, file_path in enumerate(files_to_delete, start=1):

        if cancel_callback and cancel_callback():
            raise Exception("User cancelled")

        try:

            os.remove(file_path)

            results.append(
                {
                    "file": file_path,
                    "status": "Deleted"
                }
            )

        except Exception as e:

            results.append(
                {
                    "file": file_path,
                    "status": f"FAILED: {e}"
                }
            )

        if progress_callback:

            progress_callback(
                current,
                total,
                file_path
            )

    return results