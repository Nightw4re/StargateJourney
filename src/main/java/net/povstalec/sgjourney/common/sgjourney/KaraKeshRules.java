package net.povstalec.sgjourney.common.sgjourney;

/** Shared hand-device predicates used by the Minecraft and Horizon event adapters. */
public final class KaraKeshRules
{
    public static boolean canSwitchMode(boolean allowed, boolean sneaking)
    {
        return allowed && sneaking;
    }

    public static boolean canAffectTarget(boolean allowed, boolean coolingDown, boolean sneaking)
    {
        return allowed && !coolingDown && !sneaking;
    }

    public static boolean canAttackBlock(boolean creative)
    {
        return !creative;
    }
}

