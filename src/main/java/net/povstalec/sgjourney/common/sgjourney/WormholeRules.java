package net.povstalec.sgjourney.common.sgjourney;

/** Wormhole geometry and direction rules shared with the generated Rust adapter. */
public final class WormholeRules
{
	public static final double INNER_RADIUS = 2.5;
	public static final double INNER_RADIUS_SQR = INNER_RADIUS * INNER_RADIUS;
	public static final double CANDIDATE_RADIUS = 2.5;

	public static boolean isOutsideOpening(double distanceSquared)
	{
		return distanceSquared > INNER_RADIUS_SQR;
	}

	public static boolean crossesPlane(double before, double after, double motion)
	{
		return before > 0 && after < 0 && motion < 0;
	}

	public static boolean canEnterOpening(double currentDistanceSquared, double before, double after, double motion)
	{
		return !isOutsideOpening(currentDistanceSquared) && crossesPlane(before, after, motion);
	}

	public static boolean allowsTravel(boolean enabled, boolean creativeOnly, boolean creativeOrSpectator)
	{
		return enabled || (creativeOnly && creativeOrSpectator);
	}

	public static boolean resetsActivityTimer(boolean connectionUsed, boolean hasCandidate)
	{
		return connectionUsed && hasCandidate;
	}

	/** One component of the result of expressing gate-local coordinates in a world basis. */
	public static double worldComponent(double forward, double up, double right,
										 double basisForward, double basisUp, double basisRight)
	{
		return forward * basisForward + up * basisUp + right * basisRight;
	}

	/** Exit yaw through two upright gate planes. */
	public static float rotateYaw(float yaw, float entryYaw, float exitYaw)
	{
		return yaw + (exitYaw - entryYaw) + 180;
	}

	public static double distanceAcrossDimensionsSqr(double scaleA, double scaleB,
			double ax, double ay, double az, double bx, double by, double bz)
	{
		double aToB = scaleA / scaleB;
		double bToA = scaleB / scaleA;
		if(aToB < bToA)
		{
			ax *= aToB;
			az *= aToB;
		}
		else if(bToA < aToB)
		{
			bx *= bToA;
			bz *= bToA;
		}
		double x = ax - bx;
		double y = ay - by;
		double z = az - bz;
		return x * x + y * y + z * z;
	}
}
