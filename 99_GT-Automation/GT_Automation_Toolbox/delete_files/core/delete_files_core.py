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


def delete_files(
    root_folder,
    extensions,
    progress_callback=None,
    cancel_callback=None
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