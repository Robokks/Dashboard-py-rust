// The combined source replaces both legacy path references, not the files.
export function selectedDownloadSources(paths){
    const result={...paths};
    if(result.setup_trip?.trim()){result.setup='';result.trip_limits='';}
    return result;
}
