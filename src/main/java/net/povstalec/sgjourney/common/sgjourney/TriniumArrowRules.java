package net.povstalec.sgjourney.common.sgjourney;

/** Impact threshold shared by the Java arrow and the Horizon projectile adapter. */
public final class TriniumArrowRules
{
    public static final double MIN_BREAK_SPEED = 2;
    public static final double MIN_BREAK_SPEED_SQR = MIN_BREAK_SPEED * MIN_BREAK_SPEED;

    public static boolean breaksBlock(boolean tagged, double speedSquared)
    {
        return tagged && speedSquared >= MIN_BREAK_SPEED_SQR;
    }
}

