"""Separate participant-expansion experiments; never an approved call provider."""
import io
import json
from pathlib import Path
import numpy as np
import torch
from .popsign_model import make_model
from .popsign_data import file_hash
from .classification_metrics import classification_metrics

FAMILY='popsign_participant_regularized_v1'


def decode_samples(payload, side=128, counts=(16,32)):
    import av
    if type(side) is not int or not 32<=side<=192 or any(c not in (16,32) for c in counts):
        raise ValueError('Unsupported bounded sampling contract')
    if not 0<len(payload)<=16*1024**2:raise ValueError('Video size bound exceeded')
    images=[];times=[];dimensions=None
    with av.open(io.BytesIO(payload),format='mov',options={'enable_drefs':'0'}) as video:
        if len(video.streams.video)!=1:raise ValueError('Expected one source video stream')
        video.streams.video[0].codec_context.thread_count=1
        for count,frame in enumerate(video.decode(video=0),1):
            if count>1800 or not (0<frame.width<=4096 and 0<frame.height<=4096):raise ValueError('Decode bound exceeded')
            if dimensions is not None and dimensions!=(frame.width,frame.height):raise ValueError('Changing dimensions')
            dimensions=frame.width,frame.height
            if frame.pts is None or frame.time_base is None:raise ValueError('Missing source timing')
            stamp=float(frame.pts*frame.time_base)
            if not np.isfinite(stamp) or (times and (stamp<=times[-1] or stamp-times[0]>30)):
                raise ValueError('Nonfinite/nonmonotonic/excessive source timing')
            times.append(stamp)
            scale=side/max(frame.width,frame.height)
            width,height=max(1,round(frame.width*scale)),max(1,round(frame.height*scale))
            image=frame.reformat(width=width,height=height,format='rgb24').to_ndarray()
            canvas=np.full((side,side,3),127,np.uint8)
            x,y=(side-width)//2,(side-height)//2;canvas[y:y+height,x:x+width]=image;images.append(canvas)
    if len(images)<3:raise ValueError('Too few frames')
    indices={str(c):np.linspace(0,len(images)-1,c).round().astype(int).tolist() for c in counts}
    return {c:np.stack([images[i] for i in indices[str(c)]]) for c in counts}, {
        'source_frames':len(images),'duration_ms':(times[-1]-times[0])*1000,'sampled_frame_indices':indices,
        'width':dimensions[0],'height':dimensions[1],'audio_streams_ignored':True}


def make_regularized_model(labels,dropout):
    if not 0<=dropout<=.5:raise ValueError('Unsupported dropout')
    model=make_model(label_count=len(labels))
    # Reuse the original classifier initialization, including for the zero-dropout control.
    model.classifier=torch.nn.Sequential(torch.nn.Dropout(dropout),model.classifier)
    return model


def features(images,indices):
    values=np.asarray(images[indices])
    if values.dtype!=np.uint8 or values.ndim!=5 or values.shape[1] not in (16,32) or values.shape[2:]!=(128,128,3):
        raise ValueError('Expected the pinned whole-clip frame cache')
    x=torch.from_numpy(values.copy()).float().movedim(-1,-3)/127.5-1
    return torch.cat((torch.zeros_like(x[:,:1]),x[:,1:]-x[:,:-1]),dim=1)/2


def evaluate(model,images,targets,indices,labels):
    model.eval();outputs=[]
    with torch.inference_mode():
        for start in range(0,len(indices),6):outputs.append(model(features(images,indices[start:start+6])))
    logits=torch.cat(outputs)
    if not torch.isfinite(logits).all():raise ValueError('Nonfinite evaluation')
    y=targets[indices]
    result=classification_metrics(y.tolist(),logits.argmax(-1).tolist(),labels)
    result.update(cross_entropy=float(torch.nn.functional.cross_entropy(logits,y)),
        softmax_max_mean_uncalibrated=float(logits.softmax(-1).max(-1).values.mean()))
    return result


def load_checkpoint(root):
    root=Path(root);config=json.loads((root/'model.json').read_text());labels=config.get('labels',[])
    if (config.get('model_family')!=FAMILY or config.get('frames') not in (16,32) or config.get('side')!=128
        or config.get('representation')!='temporal_difference' or not 2<=len(labels)<=250
        or not all(isinstance(x,str) for x in labels) or len(set(labels))!=len(labels)
        or config.get('initialization')!='random_no_pretrained_weights' or config.get('pretrained_dependencies')!=[]
        or config.get('training_dataset')!='popsign_v1_0' or not 0<=config.get('dropout',-1)<=.5
        or config.get('quality_validated') is not False or config.get('production_promotion') is not False
        or file_hash(root/'model.pt')!=config.get('checkpoint_sha256')):
        raise ValueError('Expected a pinned experimental participant checkpoint')
    model=make_regularized_model(labels,config['dropout'])
    model.load_state_dict(torch.load(root/'model.pt',map_location='cpu',weights_only=True),strict=True)
    return model.eval(),config
