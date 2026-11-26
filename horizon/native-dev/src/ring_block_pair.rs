//! Vanilla block-state writes are outside the block-entity transaction journal.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Failure { Refused, CouldNotRestore }

/// Apply two checked writes after all fallible journaled data changes.
/// The callback reports whether it actually changed the expected block.
pub(super) fn apply<T: Copy>(
    [first,second]:[T;2], mut write:impl FnMut(T,bool)->Result<bool,()>,
)->Result<(),Failure>{
    let changed=write(first,false).map_err(|_|Failure::Refused)?;
    if write(second,false).is_ok(){return Ok(())}
    if changed && write(first,true).is_err(){return Err(Failure::CouldNotRestore)}
    Err(Failure::Refused)
}

#[cfg(test)]
mod tests{
    use super::*;

    #[test]
    fn refused_second_endpoint_restores_exact_first_state_for_start_and_finish(){
        for (before,after) in [(false,true),(true,false)]{
            let mut states=[before;2];
            let mut calls=Vec::new();
            let result=apply([0,1],|i,undo|{
                calls.push((i,undo));
                if i==1{return Err(())}
                states[i]=if undo{before}else{after};
                Ok(true)
            });
            assert_eq!(result,Err(Failure::Refused));
            assert_eq!(states,[before;2]);
            assert_eq!(calls,[(0,false),(1,false),(0,true)]);
        }
    }

    #[test]
    fn already_matching_or_replaced_blocks_are_never_blindly_reverted(){
        let mut calls=Vec::new();
        let result=apply([0,1],|index,revert|{
            calls.push((index,revert));
            if index==1{Err(())}else{Ok(false)}
        });
        assert_eq!(result,Err(Failure::Refused));
        assert_eq!(calls,[(0,false),(1,false)]);
        assert_eq!(apply([0,1],|index,revert| if index==1||revert{Err(())}else{Ok(true)}),Err(Failure::CouldNotRestore));
        assert_eq!(apply([0,1],|_,_|Ok(true)),Ok(()));
    }
}
